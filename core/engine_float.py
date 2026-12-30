"""フローティングバー状態の IPC 送信とホットキー表示。"""
from __future__ import annotations

from typing import Any, Callable

from core.engine_ipc import emit_event
from core.settings import settings_manager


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


def hotkey_display() -> str:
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
