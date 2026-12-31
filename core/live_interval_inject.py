"""
録音中に一定時間ごとに転写し、文末で切った文グループをすぐカーソル位置へ注入する。

ライブ経路では文字数比率で音声を切らない。verbose_json の segment 時刻と
一致する完結文末だけを確定し、曖昧なら音声を保持して停止時に処理する。

文末の扱いは sentence_split.choose_live_injection_emit_cut に従う。
「今回の転写で最新と判断した文末」は出さず、その一つ前の文末までを注入する（言語共通）。
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from typing import Any

from core.audio import AudioRecorder
from core.dictionary import dictionary_manager
from core.injector import inject_text
from core.license import license_manager
from core.word_count import count_words
from core.sentence_split import choose_live_injection_emit_cut
from core.settings import settings_manager
from core.transcriber import LiveTranscript, Transcriber

logger = logging.getLogger(__name__)

_live_diag_recording_id = ""
_LIVE_ALIGN_IGNORE = frozenset(" \t\n\r　、。．,.!?！？・")

# 接続部の重複照合では句読点と空白の差を無視する。
_LIVE_OVERLAP_IGNORE = frozenset(" \t\n\r　、。．,.!?！？・")
# 「は」「の」など短い一致では削らない。
_LIVE_OVERLAP_MIN_CHARS = 4
_LIVE_OVERLAP_LONG_CHARS = 8
_LIVE_SENTENCE_END = frozenset("。．.!?！？")


def _live_overlap_key(text: str) -> tuple[str, list[int]]:
    """照合用文字列と、各文字の直後にあたる原文 exclusive index。"""
    chars: list[str] = []
    ends: list[int] = []
    for i, ch in enumerate(text or ""):
        if ch in _LIVE_OVERLAP_IGNORE:
            continue
        chars.append(ch)
        ends.append(i + 1)
    return "".join(chars), ends


def _overlap_starts_on_boundary(previous: str, prev_key_len: int, overlap: int) -> bool:
    """一致部分が前回文の文頭、または文末句点の直後から始まっているか。"""
    if overlap <= 0 or prev_key_len < overlap:
        return False
    _key, ends = _live_overlap_key(previous)
    start_key = prev_key_len - overlap
    if start_key <= 0:
        return True
    start_orig = ends[start_key - 1]
    before = (previous or "")[:start_orig].rstrip()
    return bool(before) and before[-1] in _LIVE_SENTENCE_END


def strip_repeated_live_prefix(previous: str, incoming: str) -> str:
    """既注入末尾と次回先頭の重複を除く。短い助詞の一致では削らない。"""
    prev = previous or ""
    inc = incoming or ""
    if not inc.strip():
        return ""
    if not prev.strip():
        return inc

    prev_key, _prev_ends = _live_overlap_key(prev)
    inc_key, inc_ends = _live_overlap_key(inc)
    if not prev_key or not inc_key:
        return inc

    best = 0
    limit = min(len(prev_key), len(inc_key))
    for k in range(limit, _LIVE_OVERLAP_MIN_CHARS - 1, -1):
        if prev_key.endswith(inc_key[:k]):
            best = k
            break
    if best < _LIVE_OVERLAP_MIN_CHARS:
        return inc

    cut = inc_ends[best - 1]
    matched = inc[:cut]
    ends_on_punct = any(ch in _LIVE_SENTENCE_END for ch in matched)
    safe = (
        best >= _LIVE_OVERLAP_LONG_CHARS
        or ends_on_punct
        or _overlap_starts_on_boundary(prev, len(prev_key), best)
        or best == len(inc_key)
    )
    if not safe:
        return inc

    while cut < len(inc) and inc[cut] in _LIVE_OVERLAP_IGNORE:
        cut += 1
    return inc[cut:].lstrip()


def begin_live_diag_session(recording_id: str | None = None) -> str:
    """録音単位のライブ診断 ID を開始する。本文は既定ログに出さない。"""
    global _live_diag_recording_id
    _live_diag_recording_id = (recording_id or "").strip() or uuid.uuid4().hex[:12]
    _live_diag("session_begin")
    return _live_diag_recording_id


def _live_diag_enabled() -> bool:
    flag = (os.environ.get("VOXERA_LIVE_DIAG") or "").strip().lower()
    return flag in ("1", "true", "yes", "on")


def _live_diag(event: str, **fields: Any) -> None:
    body_ok = (os.environ.get("VOXERA_LIVE_DIAG_BODY") or "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    safe: dict[str, Any] = {}
    for key, value in fields.items():
        if key in ("text", "body", "voice", "emit", "dict_before", "dict_after") and not body_ok:
            safe[f"{key}_len"] = len(str(value or ""))
            continue
        safe[key] = value
    line = "live diag id=%s event=%s %s" % (
        _live_diag_recording_id or "-",
        event,
        " ".join(f"{k}={v}" for k, v in safe.items()),
    )
    if _live_diag_enabled() or event in ("hold", "fallback_json", "session_begin", "stop_remain"):
        logger.warning(line)
        return
    logger.debug(line)


def _live_sig_chars(text: str) -> str:
    return "".join(ch for ch in (text or "") if ch not in _LIVE_ALIGN_IGNORE)


def consume_samples_for_segment_cut(
    voice: str,
    cut: int | None,
    segments: list[dict[str, Any]] | None,
    sample_rate: int,
    window_samples: int,
) -> tuple[int | None, str]:
    """完結文末が segment 境界と一致するときだけ、消費サンプル数を返す。

    文字数比率では切らない。一致しない・segment が無いときは None。
    """
    if cut is None or int(cut) <= 0:
        return None, "no_cut"
    segs = list(segments or [])
    if not segs:
        return None, "no_segments"
    target = _live_sig_chars((voice or "")[: int(cut)])
    if not target:
        return None, "empty_cut"

    acc = ""
    chosen: int | None = None
    for i, seg in enumerate(segs):
        acc += _live_sig_chars(str(seg.get("text") or ""))
        if len(acc) < len(target):
            continue
        chosen = i
        break
    if chosen is None:
        return None, "cut_unmapped"
    if not acc.startswith(target):
        return None, "align_mismatch"
    if len(acc) > len(target):
        return None, "cut_inside_segment"

    try:
        end_sec = float(segs[chosen].get("end"))
    except (TypeError, ValueError):
        return None, "segment_end_invalid"
    if end_sec <= 0:
        return None, "segment_end_invalid"
    if chosen + 1 < len(segs):
        try:
            next_start = float(segs[chosen + 1].get("start"))
        except (TypeError, ValueError):
            next_start = end_sec
        if next_start > end_sec:
            end_sec = next_start
    samples = int(round(end_sec * float(sample_rate)))
    samples = max(1, min(samples, int(window_samples)))
    return samples, "segment_end"


def live_transcript_from_transcriber(
    transcriber: Transcriber,
    audio: Any,
    screen_words: list[str],
) -> LiveTranscript:
    """ライブ専用 API があれば使い、無ければ json 転写へ落とす。"""
    live_fn = getattr(transcriber, "transcribe_live", None)
    if callable(live_fn):
        result = live_fn(audio, screen_context_words=screen_words)
        if isinstance(result, LiveTranscript):
            return result
        if isinstance(result, str):
            return LiveTranscript(text=result, segments=[], response_format="json")
    text = transcriber.transcribe(audio, screen_context_words=screen_words)
    return LiveTranscript(
        text=(text or ""),
        segments=[],
        response_format="json",
        prompt_kind="full",
    )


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
        self._emitted_text = ""
        self._emit_lock = threading.Lock()
        self._consumed_samples = 0
        self._hold_buffer_samples = 0

    @property
    def had_emissions(self) -> bool:
        """いずれかの文グループを注入済みなら True（残り無音のみの停止時に no_audio を抑止）。"""
        return self._emitted

    @property
    def emitted_text(self) -> str:
        """これまでに注入した本文。停止後の残り転写との接続重複除去に使う。"""
        return self._emitted_text

    def start(self) -> None:
        self._stop.clear()
        self._warned_license = False
        self._emitted = False
        self._emitted_text = ""
        self._consumed_samples = 0
        self._hold_buffer_samples = 0
        begin_live_diag_session()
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
            self._emitted_text = (self._emitted_text + prefix + t).strip()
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
                if (
                    self._hold_buffer_samples
                    and tot < self._hold_buffer_samples + self._interval_samples
                    and not stopped
                ):
                    time.sleep(0.18)
                    continue

                take = min(tot, self._max_window_samples)
                audio = self._rec.copy_prefix_samples(take)
                if audio.size == 0:
                    time.sleep(0.1)
                    continue

                abs_start = int(self._consumed_samples)
                abs_end = abs_start + int(take)
                sr = int(self._rec.sample_rate)

                if not AudioRecorder.has_voice_activity(audio, sr):
                    popped = self._rec.pop_prefix_samples(take)
                    if popped is None:
                        time.sleep(0.05)
                    else:
                        self._consumed_samples += int(take)
                        _live_diag(
                            "silence_pop",
                            abs_start=abs_start,
                            abs_end=abs_end,
                            consume=int(take),
                            reason="no_voice",
                        )
                    continue

                live = live_transcript_from_transcriber(
                    self._tr, audio, self._screen_words,
                )
                voice = (live.text or "").strip()
                if live.response_format != "verbose_json" or not live.segments:
                    _live_diag(
                        "fallback_json" if live.response_format != "verbose_json" else "hold",
                        abs_start=abs_start,
                        abs_end=abs_end,
                        window=int(take),
                        reason="no_segments",
                        fmt=live.response_format,
                        prompt=live.prompt_kind,
                        segs=len(live.segments or []),
                        voice=voice,
                    )
                    self._hold_buffer_samples = int(tot)
                    time.sleep(0.18)
                    continue
                if not voice:
                    _live_diag(
                        "hold",
                        abs_start=abs_start,
                        abs_end=abs_end,
                        window=int(take),
                        reason="empty_transcript",
                        fmt=live.response_format,
                        prompt=live.prompt_kind,
                    )
                    self._hold_buffer_samples = int(tot)
                    time.sleep(0.12)
                    continue

                L = int(take)
                min_char = int(len(voice) * (self._interval_samples / max(L, 1)))
                at_max = take >= self._max_window_samples
                cut = choose_live_injection_emit_cut(
                    voice,
                    min_char,
                    at_max_window=at_max,
                )
                consumed, cut_reason = consume_samples_for_segment_cut(
                    voice,
                    cut,
                    live.segments,
                    sr,
                    L,
                )
                _live_diag(
                    "window",
                    abs_start=abs_start,
                    abs_end=abs_end,
                    window=L,
                    cut_char=cut if cut is not None else -1,
                    consume=consumed if consumed is not None else -1,
                    reason=cut_reason if cut is not None else "no_sentence_cut",
                    fmt=live.response_format,
                    prompt=live.prompt_kind,
                    segs=len(live.segments),
                    voice=voice,
                )
                if cut is None or consumed is None:
                    _live_diag(
                        "hold",
                        abs_start=abs_start,
                        abs_end=abs_end,
                        window=L,
                        reason=cut_reason if cut is not None else "no_sentence_cut",
                        at_max=int(at_max),
                        prompt=live.prompt_kind,
                    )
                    self._hold_buffer_samples = int(tot)
                    time.sleep(0.12)
                    continue
                self._hold_buffer_samples = 0

                emit_raw = voice[:cut].strip()
                if not emit_raw:
                    time.sleep(0.08)
                    continue

                emit_show = dictionary_manager.apply(emit_raw)
                try:
                    from core.spoken_literals import log_literal_stage

                    log_literal_stage("live_stt", emit_raw)
                    log_literal_stage("live_dictionary", emit_show)
                except Exception:
                    pass
                _live_diag(
                    "dict",
                    abs_start=abs_start,
                    abs_end=abs_end,
                    dict_before=emit_raw,
                    dict_after=emit_show,
                    prompt=live.prompt_kind,
                )
                try:
                    lang = (settings_manager.get_language_code() or "ja").strip().lower()
                    if lang == "ja" or lang.startswith("ja-"):
                        from core.proofreader import format_ja_live_segment

                        emit_show = format_ja_live_segment(emit_show)
                        from core.spoken_literals import log_literal_stage

                        log_literal_stage("live_format", emit_show)
                except Exception as e:
                    logger.debug("Live inject punctuation format skipped: %s", e)
                emit_show = strip_repeated_live_prefix(self._emitted_text, emit_show)
                if not emit_show.strip():
                    popped = self._rec.pop_prefix_samples(consumed)
                    if popped is None:
                        logger.warning("Live inject: pop_prefix_samples failed")
                        break
                    self._consumed_samples += int(consumed)
                    continue

                if self._emit(emit_show):
                    break

                popped = self._rec.pop_prefix_samples(consumed)
                if popped is None:
                    logger.warning("Live inject: pop_prefix_samples failed")
                    break
                self._consumed_samples += int(consumed)

        except Exception:
            logger.error("Live interval inject thread error", exc_info=True)
