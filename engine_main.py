"""
Voxera ヘッドレスエンジン（デスクトップシェル子プロセス）

録音・転写・注入・ホットキー。UI は JSON Lines で親にイベント送信。
"""
from __future__ import annotations

# ロギング初期化（stdout は IPC 専用）。他 core import より先に実行される。
from core.engine_boot import ready as _engine_boot_ready

import logging
import signal
import threading
import time as time_module
from typing import Callable

from core.account import account_manager
from core.api_config import get_groq_config, get_llm_config
from core.audio import AudioRecorder
from core.engine_float import FloatUiBridge, hotkey_display
from core.engine_ipc import emit_event, start_stdin_command_loop
from core.engine_ipc_dispatch import (
    EngineIpcContext,
    handle_ipc,
    start_cloud_pull_on_startup,
)
from core.engine_pipeline import (
    MAX_SELECTION_INSTRUCTION_AUDIO_SEC,
    execute_recording_stop_pipeline,
    extract_context_words,
)
from core.history import HistoryManager
from core.i18n import set_locale, tr
from core.injector import InjectionError, cleanup_clipboard_markers, get_selected_text_fast
from core.live_interval_inject import LiveIntervalInjector
from core.llm_client import LLMClient
import core.llm_client as llm_client_module
from core.platform import IS_WINDOWS, HotkeyManager
from core.proofreader import text_proofreader
from core.settings import settings_manager
from core.transcriber import Transcriber
from core.updater import check_for_update

logger = logging.getLogger(__name__)

set_locale("en")

SILENCE_TIMEOUT_SEC = 15.0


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


def _initialize_llm_client() -> None:
    api_key, model, base_url = get_llm_config()
    try:
        llm_client_module.llm_client = LLMClient(
            api_key=api_key, model=model, base_url=base_url,
        )
    except Exception as e:
        logger.warning("Failed to initialize LLM client: %s", e)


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
    ui.set_hotkey_label_fn(hotkey_display)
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
    hotkey_capture_active = False
    recording_force_paste = False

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
        from core.hotkey_bind import hotkey_enabled, hotkeys_conflict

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

        paste_mod = settings_manager.get("hotkey_paste_modifier", "")
        paste_key = settings_manager.get("hotkey_paste_key", "")
        paste_mod = (paste_mod or "").strip()
        paste_key = (paste_key or "").strip()
        if hotkey_enabled(paste_mod, paste_key) and not hotkeys_conflict(
            mod, key, paste_mod, paste_key,
        ):
            paste_hk_state.set_single_key_mode(not paste_mod)
            hotkey_mgr.register_hotkey_win(
                paste_mod, paste_key,
                paste_hk_state.win_modifier_press,
                paste_hk_state.win_modifier_release,
                paste_hk_state.win_activation_press,
                paste_hk_state.win_activation_release,
            )
            logger.info(
                "Paste hotkey registered: %s",
                f"{paste_mod} + {paste_key}" if paste_mod else paste_key,
            )

    def toggle_recording(force_paste: bool = False) -> None:
        nonlocal is_processing, is_recording
        nonlocal selected_text_before_recording, had_selected_text
        nonlocal live_interval_inj, recording_force_paste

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
                stop_force_paste = recording_force_paste

                def process() -> None:
                    nonlocal is_processing, selected_text_before_recording, live_interval_inj
                    warning_shown = False

                    try:
                        warning_shown = execute_recording_stop_pipeline(
                            audio_recorder,
                            transcriber,
                            history_manager,
                            ui,
                            saved_selected=saved_selected,
                            saved_had_selected=saved_had_selected,
                            live_injector=inj,
                            force_paste=stop_force_paste,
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
                recording_force_paste = bool(force_paste)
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
                        ctx_words = extract_context_words(selected_text_before_recording)
                        live_interval_spec = (interval_sec, max_win, ctx_words)

                try:
                    audio_recorder.start_recording()
                except Exception as e:
                    logger.error("Failed to start microphone: %s", e, exc_info=True)
                    is_recording = False
                    ui.show_warning(tr("notify.mic_open_failed"))
                    ui.update_status(False)
                    return

                if live_interval_spec is not None:
                    interval_sec, max_win, ctx_words = live_interval_spec
                    live_interval_inj = LiveIntervalInjector(
                        audio_recorder,
                        transcriber,
                        interval_sec=interval_sec,
                        max_window_sec=max_win,
                        screen_words=ctx_words,
                    )
                    live_interval_inj.start()
                ui.update_status(
                    True,
                    selection_instruction_cap_sec=MAX_SELECTION_INSTRUCTION_AUDIO_SEC
                    if had_selected_text
                    else None,
                )

    def _toggle_from_record_hotkey() -> None:
        if hotkey_capture_active:
            return
        toggle_recording(False)

    def _toggle_from_paste_hotkey() -> None:
        if hotkey_capture_active:
            return
        toggle_recording(True)

    hk_state = _HotkeyState(_toggle_from_record_hotkey)
    paste_hk_state = _HotkeyState(_toggle_from_paste_hotkey)

    def set_hotkey_capture(active: bool) -> None:
        nonlocal hotkey_capture_active
        hotkey_capture_active = bool(active)

    def _silence_toggle() -> None:
        toggle_recording()

    audio_recorder.set_silence_timeout(SILENCE_TIMEOUT_SEC, _silence_toggle)

    register_hotkeys()

    def _on_startup_cloud_pull_done() -> None:
        update_transcriber_settings()
        register_hotkeys()
        ui.set_hotkey_label_fn(hotkey_display)

    start_cloud_pull_on_startup(
        history_manager,
        on_done=_on_startup_cloud_pull_done,
    )

    if settings_manager.get("auto_update_check", True):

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
    ipc_ctx = EngineIpcContext(
        history_manager=history_manager,
        audio_recorder=audio_recorder,
        hotkey_mgr=hotkey_mgr,
        ui=ui,
        stop_stdin=stop_stdin,
        update_transcriber_settings=update_transcriber_settings,
        register_hotkeys=register_hotkeys,
        hotkey_display=hotkey_display,
        set_hotkey_capture=set_hotkey_capture,
    )

    _, _stdin_stop = start_stdin_command_loop(
        on_command=lambda msg: handle_ipc(ipc_ctx, msg),
    )

    emit_event({"event": "engine_ready"})
    logger.debug("engine boot ready=%s", _engine_boot_ready)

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
