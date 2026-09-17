"""
Python エンジン ↔ デスクトップ（Electron）親プロセスの JSON Lines IPC（stdout=イベント、stdin=コマンド）。
"""
from __future__ import annotations

import json
import logging
import sys
import threading
from typing import Any, Callable

from core.unicode_sanitize import strip_utf16_surrogates

logger = logging.getLogger(__name__)

_emit_lock = threading.Lock()


def _sanitize_ipc_value(obj: Any) -> Any:
    """JSON Lines 送出用に、再帰的に文字列から不正なサロゲートを除去する。"""
    if obj is None or isinstance(obj, (bool, int, float)):
        return obj
    if isinstance(obj, str):
        return strip_utf16_surrogates(obj)
    if isinstance(obj, list):
        return [_sanitize_ipc_value(x) for x in obj]
    if isinstance(obj, dict):
        out: dict[Any, Any] = {}
        for k, v in obj.items():
            nk = strip_utf16_surrogates(k) if isinstance(k, str) else k
            out[nk] = _sanitize_ipc_value(v)
        return out
    return obj


def emit_event(obj: dict[str, Any]) -> None:
    """1 行 JSON を stdout に書き、即フラッシュする（スレッドセーフ）。

    Windows で stdout がパイプのとき、テキストラッパの flush() が OSError 22 になる
    ことがあるため、可能ならバイナリバッファへ UTF-8 で書き込む。
    """
    safe = _sanitize_ipc_value(obj)
    line = json.dumps(safe, ensure_ascii=False) + "\n"
    data = line.encode("utf-8")
    with _emit_lock:
        buf = getattr(sys.stdout, "buffer", None)
        if buf is not None:
            buf.write(data)
            buf.flush()
        else:
            sys.stdout.write(line)
            sys.stdout.flush()


def emit_reply(req_id: int | None, ok: bool, data: Any = None, error: str | None = None) -> None:
    payload: dict[str, Any] = {"event": "cmd_reply", "ok": ok}
    if req_id is not None:
        payload["id"] = req_id
    if data is not None:
        payload["data"] = data
    if error:
        payload["error"] = error
    emit_event(payload)


def start_stdin_command_loop(
    *,
    on_command: Callable[[dict[str, Any]], None],
) -> tuple[threading.Thread, threading.Event]:
    """
    stdin を別スレッドで読み、各行を JSON として on_command に渡す。
    終了用の stop Event を返す。
    """
    stop = threading.Event()

    def _reader() -> None:
        while not stop.is_set():
            try:
                line = sys.stdin.readline()
            except Exception:  # noqa: BLE001
                break
            if not line:
                break
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                logger.warning("Invalid IPC JSON: %s", line[:200])
                continue
            try:
                on_command(msg)
            except Exception as e:  # noqa: BLE001
                logger.exception("IPC command handler error: %s", e)

    t = threading.Thread(target=_reader, name="voxera-ipc-stdin", daemon=True)
    t.start()
    return t, stop
