"""
録音中に一定時間ごとに転写し、文末で切った文グループをすぐカーソル位置へ注入する。

音声と文字の対応は文字数比率で近似する（単語タイムスタンプなしのため）。

文末の扱いは sentence_split.choose_live_injection_emit_cut に従う。
「今回の転写で最新と判断した文末」は出さず、その一つ前の文末までを注入する（言語共通）。
"""
from __future__ import annotations

import logging
import threading
import time

from core.audio import AudioRecorder
from core.proofreader import (
    proofread_adds_ungrounded_insertions,
    proofread_looks_like_assistant_refusal,
    proofread_too_divergent_from_transcript,
    text_proofreader,
)
from core.dictionary import dictionary_manager
from core.injector import inject_text
from core.license import license_manager
from core.word_count import count_words
from core.sentence_split import choose_live_injection_emit_cut
from core.settings import settings_manager
from core.transcriber import Transcriber
from core.transcript_lang_match import transcript_script_matches_for_live_inject

logger = logging.getLogger(__name__)


class LiveIntervalInjector:
    """選択なし録音時のみ使用。録音停止後は stop_join してから残りを通常パイプラインへ。"""

    def __init__(
        self,
        recorder: AudioRecorder,
        transcriber: Transcriber,
        *,
        interval_sec: float,
        max_window_sec: float,
        screen_words: list[str],
    ) -> None:
        self._rec = recorder
        self._tr = transcriber
        sr = int(recorder.sample_rate)
        self._interval_samples = max(sr, int(float(interval_sec) * sr))
        self._max_window_samples = max(
            self._interval_samples,
            int(float(max_window_sec) * sr),
        )
        self._screen_words = list(screen_words)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._warned_license = False
        self._emitted = False
        self._emit_lock = threading.Lock()

    @property
    def had_emissions(self) -> bool:
        """いずれかの文グループを注入済みなら True（残り無音のみの停止時に no_audio を抑止）。"""
        return self._emitted

    def start(self) -> None:
        self._stop.clear()
        self._warned_license = False
        self._emitted = False
        self._thread = threading.Thread(
            target=self._run,
            daemon=True,
            name="vox-live-interval-inject",
        )
        self._thread.start()
        logger.info(
            "Live interval inject: interval=%.1fs max_window=%.1fs @ %d Hz",
            self._interval_samples / float(self._rec.sample_rate),
            self._max_window_samples / float(self._rec.sample_rate),
            self._rec.sample_rate,
        )

    def request_stop(self) -> None:
        """録音終了処理より先に呼ぶ。残りバッファのライブ転写ループを即打ち切る（本編は stop_recording 側）。"""
        self._stop.set()

    def join_worker(self, timeout: float = 90.0) -> None:
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None

    def stop_join(self, timeout: float = 90.0) -> None:
        self.request_stop()
        self.join_worker(timeout=timeout)

    def _emit(self, text: str) -> bool:
        """True if skipped (license)."""
        t = (text or "").strip()
        if not t:
            return False
        w = count_words(t, language=settings_manager.get_language_code())
        if not license_manager.can_use_words(w):
            if not self._warned_license:
                self._warned_license = True
                logger.warning("Live inject skipped: transcription quota exceeded")
            return True
        license_manager.record_usage_words(w)
        with self._emit_lock:
            prefix = "\n" if self._emitted else ""
            self._emitted = True
        inject_text(prefix + t)
        return False

    def _run(self) -> None:
        try:
            while True:
                if self._stop.is_set():
                    break
                with self._rec.lock:
                    recording = self._rec.is_recording
                tot = self._rec.total_buffer_samples()
                stopped = self._stop.is_set() and not recording

                if tot < self._interval_samples:
                    if stopped:
                        break
                    time.sleep(0.18)
                    continue

                take = min(tot, self._max_window_samples)
                audio = self._rec.copy_prefix_samples(take)
                if audio.size == 0:
                    time.sleep(0.1)
                    continue

                if not AudioRecorder.has_voice_activity(audio, self._rec.sample_rate):
                    popped = self._rec.pop_prefix_samples(take)
                    if popped is None:
                        time.sleep(0.05)
                    continue

                voice = self._tr.transcribe(
                    audio, screen_context_words=self._screen_words,
                )
                proofread = None

                voice = (voice or "").strip()
                if not voice:
                    self._rec.pop_prefix_samples(take)
                    continue

                if proofread and proofread_looks_like_assistant_refusal(voice, proofread):
                    proofread = None
                if proofread and proofread_too_divergent_from_transcript(voice, proofread):
                    proofread = None
                if proofread and proofread_adds_ungrounded_insertions(voice, proofread):
                    proofread = None

                L = int(take)
                min_char = int(len(voice) * (self._interval_samples / max(L, 1)))
                at_max = take >= self._max_window_samples
                cut = choose_live_injection_emit_cut(
                    voice,
                    min_char,
                    at_max_window=at_max,
                )
                if cut is None:
                    if at_max:
                        popped = self._rec.pop_prefix_samples(self._interval_samples)
                        if popped is None:
                            time.sleep(0.05)
                        else:
                            logger.debug(
                                "Live inject: max window but no safe sentence; "
                                "advanced audio by one interval without emit",
                            )
                    else:
                        time.sleep(0.12)
                    continue

                consumed = max(
                    1,
                    min(int(L * (cut / max(len(voice), 1))), L),
                )

                emit_raw = voice[:cut].strip()
                if not emit_raw:
                    time.sleep(0.08)
                    continue

                lang_code = settings_manager.get_language_code()
                if proofread and len(proofread) == len(voice):
                    ps = proofread[:cut].strip()
                    if (
                        ps
                        and emit_raw
                        and transcript_script_matches_for_live_inject(lang_code, emit_raw)
                        and not transcript_script_matches_for_live_inject(lang_code, ps)
                    ):
                        emit_show = emit_raw
                        logger.debug(
                            "Live inject: preferring raw transcript over pipeline "
                            "proofread (script mismatch vs language=%s)",
                            lang_code,
                        )
                    else:
                        emit_show = ps or emit_raw
                else:
                    emit_show = emit_raw

                emit_show = dictionary_manager.apply(emit_show)

                if self._emit(emit_show):
                    break

                popped = self._rec.pop_prefix_samples(consumed)
                if popped is None:
                    logger.warning("Live inject: pop_prefix_samples failed")
                    break

        except Exception:
            logger.error("Live interval inject thread error", exc_info=True)
