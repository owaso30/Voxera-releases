"""画面語を Whisper prompt 向けに短く安全に整える。"""
from __future__ import annotations

import re
import unicodedata

from core.unicode_sanitize import strip_utf16_surrogates

MAX_HINT_WORDS = 24
MAX_HINT_CHARS = 120
MAX_WORD_CHARS = 24
MIN_WORD_CHARS = 2

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_URL_RE = re.compile(r"https?://|www\.", re.I)
_EMAIL_RE = re.compile(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", re.I)
_SECRETISH_RE = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|bearer\s)",
    re.I,
)
_HAS_LETTER_RE = re.compile(r"[A-Za-z\u3040-\u30ff\u4e00-\u9fff]")


def sanitize_hint_word(word: str) -> str:
    w = strip_utf16_surrogates(unicodedata.normalize("NFKC", word or ""))
    w = _CONTROL_RE.sub("", w).strip()
    w = w.strip(".,;:!?、。・「」『』（）()[]{}<>\"'`")
    if len(w) < MIN_WORD_CHARS or len(w) > MAX_WORD_CHARS:
        return ""
    if w.isdigit():
        return ""
    if _URL_RE.search(w) or _EMAIL_RE.search(w) or _SECRETISH_RE.search(w):
        return ""
    if not _HAS_LETTER_RE.search(w):
        return ""
    return w


def _hint_sort_key(word: str) -> tuple[int, int, str]:
    has_kanji = 1 if re.search(r"[\u4e00-\u9fff]", word) else 0
    # 人名・固有名詞は短い漢字語が多いので、漢字を先に、同条件は短めを優先して枠内に多く入れる
    return (-has_kanji, len(word), word)


def select_screen_hint_words(
    words: list[str] | None,
    *,
    already: set[str] | None = None,
    extra: list[str] | None = None,
) -> list[str]:
    seen = set(already or ())
    picked: list[str] = []
    pool: list[str] = []
    for raw in list(words or []) + list(extra or []):
        w = sanitize_hint_word(raw)
        if not w or w in seen:
            continue
        seen.add(w)
        pool.append(w)
    pool.sort(key=_hint_sort_key)
    total = 0
    for w in pool:
        add = len(w) + (1 if picked else 0)
        if len(picked) >= MAX_HINT_WORDS:
            break
        if total + add > MAX_HINT_CHARS:
            continue
        picked.append(w)
        total += add
    return picked


def app_kind_hint_words(window_title: str | None) -> list[str]:
    title = (window_title or "").lower()
    if not title:
        return []
    if any(k in title for k in ("visual studio code", "vscode", "cursor", "pycharm")):
        return ["関数", "変数", "コード"]
    if any(k in title for k in ("outlook", "gmail", "thunderbird", "mail")):
        return ["件名", "本文"]
    if any(k in title for k in ("excel", "spreadsheet", "スプレッドシート")):
        return ["セル", "シート"]
    if any(k in title for k in ("word", "ドキュメント", "google docs")):
        return ["見出し", "本文"]
    return []


def merge_prompt_hint_words(
    screen_words: list[str] | None,
    *,
    window_title: str | None = None,
    learned_words: list[str] | None = None,
    dictionary_words: list[str] | None = None,
) -> list[str]:
    already = {w.strip() for w in (dictionary_words or []) if isinstance(w, str) and w.strip()}
    extra = app_kind_hint_words(window_title) + list(learned_words or [])
    return select_screen_hint_words(screen_words, already=already, extra=extra)
