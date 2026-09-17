"""
Voxera ヘッドレスエンジン（デスクトップシェル子プロセス）

録音・転写・注入・ホットキー。UI は JSON Lines で親にイベント送信。
"""
from __future__ import annotations

import io
import logging
import os
import re
import signal
import sys
import threading
import time as time_module
from logging.handlers import RotatingFileHandler
from typing import Any, Callable

# ---------------------------------------------------------------------------
# ロギング（stderr のみ — stdout は IPC 専用）
# ---------------------------------------------------------------------------

_log_datefmt = "%Y-%m-%d %H:%M:%S"
_console_fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_file_fmt = "%(asctime)s [%(levelname)s] %(message)s"

logging.basicConfig(
    level=logging.INFO,
    format=_console_fmt,
    datefmt=_log_datefmt,
    stream=sys.stderr,
)

from core.app_paths import get_data_dir, get_log_dir

_file_log_path = os.path.join(get_log_dir(), "voxera.log")
try:
    _file_handler = RotatingFileHandler(
        _file_log_path,
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    _file_handler.setFormatter(logging.Formatter(_file_fmt, datefmt=_log_datefmt))
    # voxera.log には WARNING 以上のみ（INFO は stderr のみ。大量の通常転写はファイルに出さない）
    _file_handler.setLevel(logging.WARNING)
    logging.getLogger().addHandler(_file_handler)
except OSError as e:
    print(
        f"voxera: voxera.log not opened ({e!r}); target was {_file_log_path!r}",
        file=sys.stderr,
    )

logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

logger = logging.getLogger(__name__)

try:
    logger.info(
        "voxera engine: VOXERA_APP_ROOT=%r data_dir=%r log_file=%r",
        ((os.environ.get("VOXERA_APP_ROOT") or "").strip() or None),
        get_data_dir(),
        _file_log_path,
    )
except OSError as e:
    logger.warning("Could not resolve or create data path for log line: %s", e)


def _log_jp_dict_runtime_capabilities() -> None:
    """辞書 apply 用の任意依存（pykakasi / jaconv）が runtime で使えるかを 1 行出す。

    AppX / PyInstaller で `pykakasi` の data が同梱漏れすると `_ja_apply_reading_unify`
    が完全に no-op になり「ローカルでは動くのに AppX で辞書が効かない」症状の主因になる。
    """
    pykakasi_ok = False
    pykakasi_err = ""
    try:
        from pykakasi import kakasi  # noqa: F401

        from core.dictionary import _ja_hiragana_reading

        sample = _ja_hiragana_reading("音声")
        pykakasi_ok = bool(sample)
        if not pykakasi_ok:
            pykakasi_err = "kakasi loaded but reading is empty"
    except Exception as e:  # noqa: BLE001
        pykakasi_err = repr(e)
    jaconv_ok = False
    try:
        import jaconv  # noqa: F401

        jaconv_ok = True
    except Exception:
        jaconv_ok = False
    if not pykakasi_ok or not jaconv_ok:
        logger.warning(
            "voxera engine: jp_dict_capabilities pykakasi=%s jaconv=%s%s",
            pykakasi_ok,
            jaconv_ok,
            f" pykakasi_err={pykakasi_err!r}" if not pykakasi_ok else "",
        )
    else:
        logger.info(
            "voxera engine: jp_dict_capabilities pykakasi=%s jaconv=%s",
            pykakasi_ok,
            jaconv_ok,
        )


_log_jp_dict_runtime_capabilities()


def _reconfigure_stdin_utf8() -> None:
    """親（シェル）が送る JSON Lines は UTF-8。Windows ではパイプ stdin が cp932 になり誤解釈されることがある。"""
    try:
        enc = (getattr(sys.stdin, "encoding", None) or "").lower().replace("-", "")
        if enc in ("utf8", "utf_8"):
            return
        buf = getattr(sys.stdin, "buffer", None)
        if buf is None:
            return
        sys.stdin = io.TextIOWrapper(
            buf,
            encoding="utf-8",
            errors="replace",
            line_buffering=True,
        )
    except Exception:
        pass


_reconfigure_stdin_utf8()

# ---------------------------------------------------------------------------
# 遅延インポートを減らすためのコア import（ロギング初期化後）
# ---------------------------------------------------------------------------

from core.i18n import set_locale, tr
from core.settings import settings_manager
from core.account import account_manager
from core.sync import sync_manager
from core.engine_ipc import emit_event, emit_reply, start_stdin_command_loop
from core.audio import AudioRecorder
from core.transcriber import Transcriber
from core.router import process_router
from core.injector import (
    InjectionError,
    execute_actions,
    get_selected_text_fast,
    replace_selected_text,
    cleanup_clipboard_markers,
)
from core.screen_context import get_screen_context_words
from core.dictionary import dictionary_manager
from core.custom_instructions import custom_instructions_manager
import core.llm_client as llm_client_module
from core.proofreader import text_proofreader
from core.history import HistoryManager
from core.license import license_manager
from core.live_interval_inject import LiveIntervalInjector
from core.word_count import count_words
from core.platform import IS_WINDOWS, HotkeyManager

import numpy as np

set_locale("en")

SILENCE_TIMEOUT_SEC = 15.0
# 選択テキストに対する音声操作指示の録音は、転写に回す音声を先頭からこの秒数に制限する。
MAX_SELECTION_INSTRUCTION_AUDIO_SEC = 15.0


def _selection_instruction_audio_should_cap(
    saved_had_selected: bool,
    saved_selected: str | None,
    live_injector: LiveIntervalInjector | None,
) -> bool:
    """ライブ貼り付け中でなく、録音開始時に選択が取れていた場合のみ True（停止時の再取得は偽陽性のため使わない）。"""
    if live_injector is not None:
        return False
    return bool(
        saved_had_selected and saved_selected and str(saved_selected).strip(),
    )


# --- Floating UI 相当（IPC） ---


class FloatUiBridge:
    """フローティングバーの状態を親プロセスへ送る。"""

    def __init__(self) -> None:
        self._hotkey_label_fn: Callable[[], str] = lambda: ""

    def set_hotkey_label_fn(self, fn: Callable[[], str]) -> None:
        self._hotkey_label_fn = fn

    def _emit_float(
        self,
        phase: str,
        message: str | None = None,
        *,
        selection_instruction_cap_sec: float | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            "event": "float_state",
            "phase": phase,
            "message": message,
            "hotkey_label": self._hotkey_label_fn(),
        }
        if phase == "recording":
            payload["selection_instruction_cap_sec"] = float(
                selection_instruction_cap_sec
                if selection_instruction_cap_sec is not None
                else 0.0,
            )
        emit_event(payload)

    def show_warning(self, message: str) -> None:
        self._emit_float("warning", message)

    def show_processing(self) -> None:
        self._emit_float("processing")

    def show_ready(self) -> None:
        self._emit_float("ready")

    def update_status(
        self,
        is_recording: bool,
        *,
        selection_instruction_cap_sec: float | None = None,
    ) -> None:
        if is_recording:
            self._emit_float(
                "recording",
                selection_instruction_cap_sec=selection_instruction_cap_sec,
            )
        else:
            self._emit_float("idle")

    def update_audio_level(self, level: float) -> None:
        emit_event({"event": "audio_level", "value": float(level)})


def _hotkey_display() -> str:
    mod = (settings_manager.get("hotkey_modifier", "left alt") or "").strip()
    key = settings_manager.get("hotkey_key", "left shift")
    names = {
        "left windows": "Win",
        "left ctrl": "Ctrl",
        "left alt": "Alt",
        "right alt": "AltGr",
        "right ctrl": "Ctrl",
        "left shift": "Shift",
        "right shift": "Shift",
        "f1": "F1",
        "f2": "F2",
        "f3": "F3",
        "f4": "F4",
        "f5": "F5",
        "f6": "F6",
        "f7": "F7",
        "f8": "F8",
        "f9": "F9",
        "f10": "F10",
        "f11": "F11",
        "f12": "F12",
        "space": "Space",
        "tab": "Tab",
        "escape": "Esc",
        "caps_lock": "Caps",
    }
    key_disp = names.get(key, key)
    if not mod:
        return key_disp
    return f"{names.get(mod, mod)}+{key_disp}"


def _extract_context_words(selected_text: str | None = None) -> list[str]:
    screen_words: list[str] = []
    if license_manager.get_feature("screen_context"):
        try:
            screen_words = get_screen_context_words()
        except Exception as e:
            logger.debug("Screen context: %s", e)

    if selected_text and selected_text.strip():
        jp = re.findall(r"[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]{2,}", selected_text)
        en = re.findall(r"[a-zA-Z0-9_\-]{2,}", selected_text)
        screen_words = list(set(screen_words + jp + en))

    return screen_words


def _initialize_llm_client() -> None:
    from core.api_config import get_llm_config
    from core.llm_client import LLMClient

    api_key, model, base_url = get_llm_config()
    try:
        llm_client_module.llm_client = LLMClient(
            api_key=api_key, model=model, base_url=base_url,
        )
    except Exception as e:
        logger.warning("Failed to initialize LLM client: %s", e)


def _multilingual_hub_enabled() -> bool:
    return bool(settings_manager.get("multilingual_hub_enabled", False))


def _use_multilingual_hub_insert(
    saved_had_selected: bool,
    saved_selected: str | None,
) -> bool:
    """カーソル挿入（テキスト未選択）時のみ転写→多言語ハブを適用。"""
    if not _multilingual_hub_enabled():
        return False
    if saved_had_selected and saved_selected and saved_selected.strip():
        return False
    return True


def _maybe_retry_asr_if_ja_explainer_hallucination(
    audio_data: np.ndarray,
    transcriber: Transcriber,
    voice_input: str,
    proofread_text: str | None,
) -> tuple[str, str | None]:
    """日本語で比較質問に続く説明文のような幻覚が出たら、辞書なしの最小 prompt で再転写する。"""
    from core.transcript_hallucination import looks_like_ja_explainer_hallucination

    if settings_manager.get_language_code() != "ja":
        return voice_input, proofread_text
    if not (voice_input or "").strip():
        return voice_input, proofread_text
    if not looks_like_ja_explainer_hallucination(voice_input):
        return voice_input, proofread_text
    alt = transcriber.transcribe(
        audio_data,
        screen_context_words=None,
        bias_only_prompt=True,
    )
    if not (alt or "").strip():
        return voice_input, proofread_text
    alt = alt.strip()
    if not looks_like_ja_explainer_hallucination(alt):
        logger.info("ASR retry (bias-only prompt): replaced explainer-like hallucination")
        return alt, None
    if len(alt) < len(voice_input) * 0.85:
        logger.info("ASR retry (bias-only prompt): using shorter transcript")
        return alt, None
    alt2 = transcriber.transcribe(
        audio_data,
        screen_context_words=None,
        empty_prompt=True,
    )
    if not (alt2 or "").strip():
        return voice_input, proofread_text
    alt2 = alt2.strip()
    if not looks_like_ja_explainer_hallucination(alt2):
        logger.info("ASR retry (empty prompt): replaced explainer-like hallucination")
        return alt2, None
    if len(alt2) < min(len(voice_input), len(alt)) * 0.9:
        logger.info("ASR retry (empty prompt): using shorter transcript")
        return alt2, None
    return voice_input, proofread_text


def _transcribed_text_after_proofread(
    voice_input: str,
    proofread_text: str | None,
    *,
    use_multilingual_hub: bool = False,
    use_llm_proofread: bool = True,
) -> tuple[str, bool]:
    """(本文, 成功)。多言語ハブ失敗時のみ成功が False。"""
    if use_multilingual_hub:
        from core.multilingual_hub import compose_output

        polished = text_proofreader.polish_local_only(voice_input)
        return compose_output(polished)

    # 通常のカーソル挿入: 既定はローカルのみ（use_llm_proofread=False）。選択編集は LLM 校正あり。
    if use_llm_proofread and proofread_text:
        from core.proofreader import (
            proofread_adds_ungrounded_insertions,
            proofread_looks_like_assistant_refusal,
            proofread_too_divergent_from_transcript,
        )

        if proofread_looks_like_assistant_refusal(voice_input, proofread_text):
            logger.warning(
                "Pipeline proofread discarded (assistant-style refusal)",
            )
            return text_proofreader.apply_post_pipeline(voice_input), True
        if proofread_too_divergent_from_transcript(voice_input, proofread_text):
            logger.warning(
                "Pipeline proofread discarded (divergent from transcript)",
            )
            return text_proofreader.apply_post_pipeline(voice_input), True
        if proofread_adds_ungrounded_insertions(voice_input, proofread_text):
            logger.warning(
                "Pipeline proofread discarded (unsupported insertions); using raw transcript",
            )
            return text_proofreader.apply_post_pipeline(voice_input), True
        return text_proofreader.apply_post_pipeline(proofread_text), True
    if not use_llm_proofread:
        return text_proofreader.polish_local_only(voice_input), True
    return text_proofreader.proofread(voice_input), True


def _start_cloud_pull_on_startup(
    history_manager: HistoryManager,
    *,
    on_done: Callable[[], None] | None = None,
) -> None:
    """ログイン時にクラウド同期をバックグラウンドで実行する。

    メインスレッドで ``done.wait`` すると stdin IPC が始まるまで Settings が
    タイムアウトするため、ブロックしない。完了後は on_done でホットキー等を再適用する。
    """
    if not account_manager.is_logged_in:
        return

    def _sync_cloud() -> None:
        ok = False
        try:
            ok, _msg = sync_manager.pull_all_from_cloud(history_manager=history_manager)
        except Exception as e:  # noqa: BLE001
            logger.warning("Cloud pull on startup: %s", e)
        if ok and on_done:
            try:
                on_done()
            except Exception as e:  # noqa: BLE001
                logger.warning("startup sync on_done: %s", e)
        if ok:
            for fname in ("settings", "dictionary", "history", "custom_instructions"):
                try:
                    emit_event({"event": "notify_data_changed", "file": fname})
                except Exception:
                    pass

    threading.Thread(target=_sync_cloud, daemon=True).start()


def _finalize_voice_pipeline(
    voice_input: str,
    proofread_text: str | None,
    history_manager: HistoryManager,
    ui: FloatUiBridge,
    *,
    saved_selected: str | None,
    saved_had_selected: bool,
) -> bool:
    """転写済みテキストからライセンス確認・注入まで。戻り値 True は警告表示済み。"""
    if not (voice_input or "").strip():
        logger.warning("No text transcribed")
        ui.show_warning(tr("notify.transcribe_fail"))
        return True

    # 停止時の get_selected_text は未選択でも偽陽性になり得るため使わない（開始時の取得のみ）。
    if saved_had_selected and saved_selected and saved_selected.strip():
        selected_text = saved_selected
    else:
        selected_text = None

    hub = _use_multilingual_hub_insert(saved_had_selected, saved_selected)

    if selected_text:
        if not license_manager.get_feature("selection_edit"):
            ui.show_warning(tr("license.feature_locked"))
            return True

        _, hub_ok, quota_ok = _process_with_selection(
            voice_input, selected_text, history_manager,
            inject=True,
            proofread_text=proofread_text,
            use_multilingual_hub=False,
            use_llm_proofread=True,
        )
        if not quota_ok:
            limit = license_manager.words_limit
            ui.show_warning(tr("license.words_exceeded", limit=f"{limit:,}"))
            return True
    else:
        # auto_proofread は廃止（常にローカル後処理のみ。サーバー校正は選択編集パイプラインのみ）
        use_llm = False
        _, hub_ok, quota_ok = _process_normal_input(
            voice_input, history_manager,
            inject=True,
            proofread_text=proofread_text,
            use_multilingual_hub=hub,
            use_llm_proofread=use_llm,
        )
        if not quota_ok:
            limit = license_manager.words_limit
            ui.show_warning(tr("license.words_exceeded", limit=f"{limit:,}"))
            return True

    if not hub_ok:
        ui.show_warning(tr("notify.multilingual_hub_fail"))

    return False


def _execute_recording_stop_pipeline(
    audio_recorder: AudioRecorder,
    transcriber: Transcriber,
    history_manager: HistoryManager,
    ui: FloatUiBridge,
    *,
    saved_selected: str | None,
    saved_had_selected: bool,
    live_injector: LiveIntervalInjector | None = None,
) -> bool:
    had_live_emissions = False
    if live_injector is not None:
        # request_stop を先に（残り音声をライブスレッドが何度も転写してブロックしない）
        live_injector.request_stop()
        audio_recorder.end_recording_input()
        live_injector.join_worker(timeout=120.0)
        had_live_emissions = live_injector.had_emissions

    audio_data = audio_recorder.stop_recording()
    if len(audio_data) == 0:
        if had_live_emissions:
            return False
        logger.warning("No audio to transcribe")
        ui.show_warning(tr("notify.no_audio"))
        return True

    if _selection_instruction_audio_should_cap(
        saved_had_selected, saved_selected, live_injector,
    ):
        cap = int(MAX_SELECTION_INSTRUCTION_AUDIO_SEC * audio_recorder.sample_rate)
        if len(audio_data) > cap:
            audio_data = np.asarray(audio_data[:cap], dtype=np.float32, copy=True)

    if not AudioRecorder.has_voice_activity(audio_data, audio_recorder.sample_rate):
        if had_live_emissions:
            return False
        logger.info("No voice activity detected, skipping API call")
        ui.show_warning(tr("notify.no_voice"))
        return True

    screen_words = _extract_context_words(saved_selected)
    use_hub = _use_multilingual_hub_insert(saved_had_selected, saved_selected)
    has_selection = bool(
        saved_had_selected and saved_selected and saved_selected.strip(),
    )
    skip_pipeline_proofread = not use_hub and not has_selection
    if use_hub:
        voice_input = transcriber.transcribe(
            audio_data, screen_context_words=screen_words,
        )
        proofread_text = None
    elif skip_pipeline_proofread:
        # パイプライン Worker（/v1/pipeline）を経由しない＝標準転写のみで往復が短い
        voice_input = transcriber.transcribe(
            audio_data, screen_context_words=screen_words,
        )
        proofread_text = None
    else:
        voice_input, proofread_text = transcriber.transcribe_pipeline(
            audio_data,
            screen_context_words=screen_words,
            skip_pipeline_proofread=False,
        )
        if not voice_input:
            voice_input = transcriber.transcribe(
                audio_data, screen_context_words=screen_words,
            )
            proofread_text = None

    voice_input, proofread_text = _maybe_retry_asr_if_ja_explainer_hallucination(
        audio_data, transcriber, voice_input, proofread_text,
    )

    if not voice_input:
        logger.warning("No text transcribed")
        ui.show_warning(tr("notify.transcribe_fail"))
        return True

    return _finalize_voice_pipeline(
        voice_input, proofread_text, history_manager, ui,
        saved_selected=saved_selected, saved_had_selected=saved_had_selected,
    )


def _process_with_selection(
    voice_input: str,
    selected_text: str,
    history_manager: HistoryManager,
    *,
    inject: bool = True,
    proofread_text: str | None = None,
    use_multilingual_hub: bool = False,
    use_llm_proofread: bool = True,
) -> tuple[str, bool, bool]:
    instruction, hub_ok = _transcribed_text_after_proofread(
        voice_input,
        proofread_text,
        use_multilingual_hub=use_multilingual_hub,
        use_llm_proofread=use_llm_proofread,
    )
    instruction = dictionary_manager.apply(instruction)
    if license_manager.get_feature("custom_instructions"):
        processed = custom_instructions_manager.apply_instructions(selected_text, instruction)
    else:
        processed = selected_text

    selected_instruction = settings_manager.get("selected_custom_instruction", None)
    if (
        selected_instruction
        and license_manager.get_feature("custom_instructions")
    ):
        processed = custom_instructions_manager.apply_instructions(processed, selected_instruction)

    if _multilingual_hub_enabled():
        from core.multilingual_hub import compose_output

        processed, lang_ok = compose_output(processed, rewrite=True)
        hub_ok = lang_ok

    _wl = settings_manager.get_language_code()
    bill = count_words(selected_text, language=_wl) + count_words(processed, language=_wl)
    if not license_manager.can_use_words(bill):
        return processed, hub_ok, False
    license_manager.record_usage_words(bill)

    if inject:
        replace_selected_text(processed, selected_text)
        history_manager.add_instruction(
            selected_text=selected_text,
            voice_input=voice_input,
            output_text=processed,
        )
    return processed, hub_ok, True


def _process_normal_input(
    voice_input: str,
    history_manager: HistoryManager,
    *,
    inject: bool = True,
    proofread_text: str | None = None,
    use_multilingual_hub: bool = False,
    use_llm_proofread: bool = True,
) -> tuple[str, bool, bool]:
    text, hub_ok = _transcribed_text_after_proofread(
        voice_input,
        proofread_text,
        use_multilingual_hub=use_multilingual_hub,
        use_llm_proofread=use_llm_proofread,
    )
    text = dictionary_manager.apply(text)

    selected_instruction = settings_manager.get("selected_custom_instruction", None)
    if license_manager.get_feature("custom_instructions"):
        text = custom_instructions_manager.apply_instructions(text, selected_instruction)

    if license_manager.get_feature("special_commands"):
        actions, router_text = process_router(text)
    else:
        actions, router_text = ([{"type": "text", "content": text}], text)

    output_parts: list[str] = []
    for action in actions:
        if action["type"] == "text":
            output_parts.append(action["content"])
        elif action["type"] == "command" and action.get("key") == "enter":
            output_parts.append("\n")
    output_text = "".join(output_parts) or router_text
    if not (output_text or "").strip():
        if (text or "").strip():
            output_text = text
            actions = [{"type": "text", "content": output_text}]
        elif (voice_input or "").strip():
            output_text = voice_input.strip()
            actions = [{"type": "text", "content": output_text}]

    bill = count_words(output_text, language=settings_manager.get_language_code())
    if not license_manager.can_use_words(bill):
        return output_text, hub_ok, False
    license_manager.record_usage_words(bill)

    if inject:
        execute_actions(actions)
        history_manager.add_transcription(
            voice_input=voice_input, output_text=output_text,
        )
    return output_text, hub_ok, True


class _HotkeyState:
    """Windows 用 2 キーコンボのエッジ検出（keyboard フックから呼ばれる）。"""

    def __init__(self, toggle: Callable[[], None]) -> None:
        self._toggle = toggle
        self._modifier_pressed = False
        self._activation_pressed = False
        self._hotkey_was_pressed = False
        self._single_key_mode = False

    def set_single_key_mode(self, enabled: bool) -> None:
        self._single_key_mode = bool(enabled)

    def _check_combo(self) -> None:
        if self._single_key_mode:
            down = self._activation_pressed
        else:
            down = self._modifier_pressed and self._activation_pressed
        if down and not self._hotkey_was_pressed:
            self._toggle()
        self._hotkey_was_pressed = down

    def win_modifier_press(self, _: object = None) -> None:
        self._modifier_pressed = True
        self._check_combo()

    def win_modifier_release(self, _: object = None) -> None:
        self._modifier_pressed = False
        if not (self._modifier_pressed and self._activation_pressed):
            self._hotkey_was_pressed = False

    def win_activation_press(self, _: object = None) -> None:
        self._activation_pressed = True
        self._check_combo()

    def win_activation_release(self, _: object = None) -> None:
        self._activation_pressed = False
        if not (self._modifier_pressed and self._activation_pressed):
            self._hotkey_was_pressed = False


def main() -> None:
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    if IS_WINDOWS:
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Voxera.Voxera.Desktop.1")
        except Exception:
            pass

    history_manager = HistoryManager(max_entries=1000)

    audio_recorder = AudioRecorder()

    from core.api_config import get_groq_config

    language_code = settings_manager.get_language_code()
    groq_api_key, groq_base_url = get_groq_config()
    transcriber = Transcriber(
        api_key=groq_api_key,
        language=language_code,
        sample_rate=16000,
        base_url=groq_base_url,
    )
    _initialize_llm_client()
    ui = FloatUiBridge()
    ui.set_hotkey_label_fn(_hotkey_display)
    audio_recorder.set_level_callback(ui.update_audio_level)

    def _llm_err(msg: str) -> None:
        ui.show_warning(msg)

    llm_client_module.set_custom_instruction_error_notify(_llm_err)

    def _on_history_changed() -> None:
        emit_event({"event": "history_changed"})

    history_manager.add_history_changed_listener(_on_history_changed)

    is_processing = False
    is_recording = False
    selected_text_before_recording: str | None = None
    had_selected_text = False
    live_interval_inj: LiveIntervalInjector | None = None
    state_lock = threading.Lock()

    hotkey_mgr = HotkeyManager()

    def update_transcriber_settings() -> None:
        nonlocal transcriber
        lang = settings_manager.get_language_code()
        groq_key, groq_base = get_groq_config()

        if transcriber.language != lang or transcriber.api_key != groq_key:
            logger.info("Reinitializing transcriber with new settings")
            transcriber = Transcriber(
                api_key=groq_key, language=lang,
                sample_rate=16000, base_url=groq_base,
            )
        else:
            transcriber.set_language(lang)

        _initialize_llm_client()
        text_proofreader.reinit_groq()

    def register_hotkeys() -> None:
        hotkey_mgr.unregister_all()
        mod = settings_manager.get("hotkey_modifier", "left alt")
        key = settings_manager.get("hotkey_key", "left shift")
        mod = (mod or "").strip()
        hk_state.set_single_key_mode(not mod)

        hotkey_mgr.register_hotkey_win(
            mod, key,
            hk_state.win_modifier_press,
            hk_state.win_modifier_release,
            hk_state.win_activation_press,
            hk_state.win_activation_release,
        )

        logger.info("Hotkey registered: %s", f"{mod} + {key}" if mod else key)

    def toggle_recording() -> None:
        nonlocal is_processing, is_recording
        nonlocal selected_text_before_recording, had_selected_text
        nonlocal live_interval_inj

        with state_lock:
            if is_processing:
                return

            if not account_manager.is_logged_in and not is_recording:
                ui.show_warning("Sign in required!")
                emit_event({"event": "open_route", "route": "settings"})
                return

            if is_recording:
                is_recording = False
                is_processing = True
                ui.show_processing()

                saved_selected = selected_text_before_recording
                saved_had_selected = had_selected_text
                inj = live_interval_inj

                def process() -> None:
                    nonlocal is_processing, selected_text_before_recording, live_interval_inj
                    warning_shown = False

                    try:
                        warning_shown = _execute_recording_stop_pipeline(
                            audio_recorder,
                            transcriber,
                            history_manager,
                            ui,
                            saved_selected=saved_selected,
                            saved_had_selected=saved_had_selected,
                            live_injector=inj,
                        )
                    except InjectionError as e:
                        logger.error("Text injection failed: %s", e, exc_info=True)
                        ui.show_warning(tr("notify.inject_failed"))
                        warning_shown = True
                    except Exception as e:
                        logger.error("Error during processing: %s", e, exc_info=True)
                        ui.show_warning(tr("notify.processing_error"))
                        warning_shown = True
                    finally:
                        is_processing = False
                        selected_text_before_recording = None
                        live_interval_inj = None
                        cleanup_clipboard_markers()
                        if not warning_shown:
                            ui.show_ready()

                threading.Thread(target=process, daemon=True).start()
            else:
                selected_text_before_recording = get_selected_text_fast()
                had_selected_text = (
                    selected_text_before_recording is not None
                    and len(selected_text_before_recording.strip()) > 0
                )

                is_recording = True
                live_interval_inj = None
                live_interval_spec: tuple[float, float, list[str]] | None = None
                if not had_selected_text and not settings_manager.get(
                    "multilingual_hub_enabled", False,
                ):
                    interval_sec = float(
                        settings_manager.get("live_transcribe_interval_sec", 15) or 0,
                    )
                    if interval_sec > 0:
                        max_win = float(
                            settings_manager.get(
                                "live_transcribe_max_window_sec", 45,
                            )
                            or 45,
                        )
                        max_win = max(max_win, interval_sec)
                        ctx = _extract_context_words(selected_text_before_recording)
                        live_interval_spec = (interval_sec, max_win, ctx)

                try:
                    audio_recorder.start_recording()
                except Exception as e:
                    logger.error("Failed to start microphone: %s", e, exc_info=True)
                    is_recording = False
                    ui.show_warning(tr("notify.mic_open_failed"))
                    ui.update_status(False)
                    return

                if live_interval_spec is not None:
                    interval_sec, max_win, ctx = live_interval_spec
                    live_interval_inj = LiveIntervalInjector(
                        audio_recorder,
                        transcriber,
                        interval_sec=interval_sec,
                        max_window_sec=max_win,
                        screen_words=ctx,
                    )
                    live_interval_inj.start()
                ui.update_status(
                    True,
                    selection_instruction_cap_sec=MAX_SELECTION_INSTRUCTION_AUDIO_SEC
                    if had_selected_text
                    else None,
                )

    hk_state = _HotkeyState(toggle_recording)

    def _silence_toggle() -> None:
        toggle_recording()

    audio_recorder.set_silence_timeout(SILENCE_TIMEOUT_SEC, _silence_toggle)

    register_hotkeys()

    def _on_startup_cloud_pull_done() -> None:
        update_transcriber_settings()
        register_hotkeys()
        ui.set_hotkey_label_fn(_hotkey_display)

    _start_cloud_pull_on_startup(
        history_manager,
        on_done=_on_startup_cloud_pull_done,
    )

    if settings_manager.get("auto_update_check", True):
        from core.updater import check_for_update

        def _on_update(has_update, version, _primary_url, _notes, err, _gh_url) -> None:
            if has_update and not err:
                emit_event(
                    {
                        "event": "tray_notification",
                        "title": tr("update.title"),
                        "body": tr("update.available_tray", version=version),
                        "level": "info",
                        "navigate_route": "settings_updates",
                    }
                )

        check_for_update(callback=_on_update)

    stop_stdin = threading.Event()

    def handle_ipc(msg: dict[str, Any]) -> None:
        cmd = msg.get("cmd")
        rid = msg.get("id")
        if cmd == "ping":
            emit_reply(rid, True, {"pong": True})
            return
        if cmd == "shutdown":
            stop_stdin.set()
            hotkey_mgr.unregister_all()
            audio_recorder.cleanup()
            emit_reply(rid, True, {})
            os._exit(0)  # noqa: S404
        if cmd == "reload_settings":
            skip_cloud = bool(msg.get("skip_cloud_pull"))
            if account_manager.is_logged_in and not skip_cloud:
                sync_manager.pull_all_from_cloud(history_manager=history_manager)
            update_transcriber_settings()
            register_hotkeys()
            ui.set_hotkey_label_fn(_hotkey_display)
            emit_reply(rid, True, {})
            return
        if cmd == "logout_account":
            account_manager.logout()
            emit_reply(rid, True, {})
            return
        if cmd == "patch_settings":
            data = msg.get("data")
            if not isinstance(data, dict):
                emit_reply(rid, False, error="invalid data")
                return
            merged = {**settings_manager.settings, **data}
            settings_manager.apply_import_dict(merged)
            settings_manager.save()
            update_transcriber_settings()
            register_hotkeys()
            ui.set_hotkey_label_fn(_hotkey_display)
            emit_reply(rid, True, {})
            return
        if cmd == "data_export":
            kind = msg.get("kind")
            if kind == "settings":
                emit_reply(rid, True, dict(settings_manager.settings))
            elif kind == "dictionary":
                emit_reply(rid, True, dictionary_manager.to_sync_payload())
            elif kind == "history":
                emit_reply(rid, True, list(history_manager.history))
            elif kind == "account":
                emit_reply(rid, True, account_manager.to_ui_json())
            elif kind == "custom_instructions":
                emit_reply(rid, True, custom_instructions_manager.to_export_dict())
            else:
                emit_reply(rid, False, error="unknown_export_kind")
            return
        if cmd == "data_import":
            kind = msg.get("kind")
            raw = msg.get("data")
            if kind == "settings":
                if not isinstance(raw, dict):
                    emit_reply(rid, False, error="invalid data")
                    return
                settings_manager.apply_import_dict(raw)
                settings_manager.save()
                # UI 経由の settings 保存でも、転写言語やホットキーを即時反映する。
                update_transcriber_settings()
                register_hotkeys()
                ui.set_hotkey_label_fn(_hotkey_display)
            elif kind == "dictionary":
                if not isinstance(raw, dict):
                    emit_reply(rid, False, error="invalid data")
                    return
                dictionary_manager.apply_import_dict(raw)
                dictionary_manager.save()
            elif kind == "history":
                if not isinstance(raw, list):
                    emit_reply(rid, False, error="invalid data")
                    return
                history_manager.hydrate_from_cloud(raw)
                history_manager.save()
            elif kind == "account":
                if not isinstance(raw, dict):
                    emit_reply(rid, False, error="invalid data")
                    return
                tok = (raw.get("session_token") or "").strip()
                if tok:
                    ok_t, err_t = account_manager.set_session_token(tok)
                    if not ok_t:
                        emit_reply(rid, False, error=str(err_t))
                        return
                else:
                    account_manager.logout()
            elif kind == "custom_instructions":
                if not isinstance(raw, dict):
                    emit_reply(rid, False, error="invalid data")
                    return
                custom_instructions_manager.apply_import_dict(raw)
                custom_instructions_manager.save()
            else:
                emit_reply(rid, False, error="unknown_import_kind")
                return
            emit_reply(rid, True, {})
            return
        if cmd == "oauth_login":
            prov_raw = msg.get("provider")
            provider = (
                str(prov_raw).strip().lower()
                if prov_raw is not None
                else "google"
            )
            if provider not in ("google", "microsoft"):
                emit_reply(rid, False, error="invalid oauth provider")
                return

            def _run() -> None:
                from core.oauth_login import login_with_oauth_one_click

                try:
                    ok, out_msg = login_with_oauth_one_click(provider)
                except Exception as e:  # noqa: BLE001
                    logger.exception("oauth_login: %s", e)
                    ok, out_msg = False, str(e)
                if ok:
                    # ワード枠: set_session 内の _pull_usage_to_align_sync_version ですでに /sync/usage GET 済み
                    # 全体の pull_all_from_cloud は従来どおり非同期（応答遅延を防ぐ）
                    emit_reply(rid, True, {"message": out_msg})
                    emit_event({"event": "notify_data_changed", "file": "account"})

                    if account_manager.is_logged_in:

                        def _post_login_pull() -> None:
                            try:
                                sync_manager.pull_all_from_cloud(
                                    history_manager=history_manager,
                                )
                            except Exception as e:  # noqa: BLE001
                                logger.warning("post-login cloud pull: %s", e)

                        threading.Thread(target=_post_login_pull, daemon=True).start()
                else:
                    emit_reply(rid, False, error=out_msg)

            threading.Thread(target=_run, daemon=True).start()
            return
        if cmd == "account_refresh":

            def _ref() -> None:
                ok, out_msg = account_manager.refresh_session()
                emit_reply(rid, ok, {"message": out_msg})
                if ok:
                    emit_event({"event": "notify_data_changed", "file": "account"})

            threading.Thread(target=_ref, daemon=True).start()
            return
        if cmd == "polar_portal":

            def _portal() -> None:
                url, fb = account_manager.fetch_polar_portal_session_url()
                chosen = url or fb
                emit_reply(rid, bool(chosen), {"url": chosen})

            threading.Thread(target=_portal, daemon=True).start()
            return
        if cmd == "polar_checkout":

            def _checkout() -> None:
                checkout_url, err_msg = account_manager.fetch_polar_checkout_session_url()
                if checkout_url:
                    emit_reply(rid, True, {"url": checkout_url})
                else:
                    emit_reply(rid, False, error=err_msg or "checkout_failed")

            threading.Thread(target=_checkout, daemon=True).start()
            return
        if cmd == "usage_stats":
            try:
                snap = license_manager.get_usage_snapshot()
                emit_reply(rid, True, snap)
            except Exception as e:  # noqa: BLE001
                emit_reply(rid, False, error=str(e))
            return
        if cmd == "check_update":
            from core.updater import check_for_update

            done = threading.Event()
            box: dict[str, object] = {}

            def cb(
                has_update: bool,
                version: str,
                primary_url: str,
                release_notes: str,
                err_msg: str,
                gh_url: str,
            ) -> None:
                box["has_update"] = has_update
                box["version"] = version
                box["primary_url"] = primary_url
                box["release_notes"] = release_notes
                box["error"] = err_msg
                box["github_url"] = gh_url
                done.set()

            check_for_update(cb)
            if not done.wait(timeout=25.0):
                emit_reply(rid, False, error="update_check_timeout")
                return
            emit_reply(rid, True, box)
            return
        emit_reply(rid, False, error=f"unknown_cmd:{cmd}")

    _, _stdin_stop = start_stdin_command_loop(on_command=handle_ipc)

    emit_event({"event": "engine_ready"})

    # メインスレッドをブロック（keyboard フック等）
    try:
        while not stop_stdin.is_set():
            time_module.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        hotkey_mgr.unregister_all()
        audio_recorder.cleanup()


if __name__ == "__main__":
    main()
