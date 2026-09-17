"""不正な UTF-16 サロゲート（U+D800–U+DFFF の孤立コードユニット）を除去し、UTF-8 で安全に送れる文字列にする。"""


def strip_utf16_surrogates(s: str) -> str:
    """孤立サロゲートを U+FFFD に置換する。"""
    if not s:
        return s
    return "".join("\ufffd" if 0xD800 <= ord(c) <= 0xDFFF else c for c in s)
