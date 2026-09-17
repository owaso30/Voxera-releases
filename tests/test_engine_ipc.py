"""engine_ipc: UTF-8 送出時のサロゲート除去。"""
import json

from core.engine_ipc import _sanitize_ipc_value
from core.unicode_sanitize import strip_utf16_surrogates


def test_strip_surrogate_replaces_lone_surrogate():
    # 孤立サロゲート（例: ユーザー入力・IME の不正結合）
    bad = "a\udc97b"
    fixed = strip_utf16_surrogates(bad)
    assert "\udc97" not in fixed
    assert "\ufffd" in fixed
    fixed.encode("utf-8")


def test_sanitize_ipc_nested():
    payload = {
        "event": "x",
        "data": {"words": ["ok", "bad\udc97"], "n": 1},
    }
    s = _sanitize_ipc_value(payload)
    line = json.dumps(s, ensure_ascii=False) + "\n"
    line.encode("utf-8")
