"""
Word counts for usage quotas (multilingual).

- Latin / most Whisper languages: alphanumeric tokens (incl. simple contractions).
- Japanese: TinySegmenter morphological tokens (not per-character).
- Chinese: jieba word segmentation.
- Korean: whitespace-delimited words (standard written Korean).

When ``language`` is omitted, it is inferred from the text (kana → ja, hangul → ko,
Han without kana → zh) for backwards compatibility; callers should pass
``settings_manager.get_language_code()`` when available.
"""
from __future__ import annotations

import logging
import re
from typing import Optional

logger = logging.getLogger(__name__)

_LATIN_TOKEN = re.compile(r"[A-Za-z0-9]+(?:['\u2019][A-Za-z0-9]+)?")

# Hiragana / Katakana
_RE_KANA = re.compile(r"[\u3040-\u309f\u30a0-\u30ff]")
# Hangul syllables
_RE_HANGUL = re.compile(r"[\uac00-\ud7af]")
# CJK Unified Ideographs (incl. JP/CN; disambiguate via ``language``)
_RE_HAN = re.compile(r"[\u4e00-\u9fff]")

_tiny_seg = None


def _get_tiny_segmenter():
    global _tiny_seg
    if _tiny_seg is None:
        from tinysegmenter import TinySegmenter

        _tiny_seg = TinySegmenter()
    return _tiny_seg


def _infer_language(text: str) -> str:
    if _RE_KANA.search(text):
        return "ja"
    if _RE_HANGUL.search(text):
        return "ko"
    if _RE_HAN.search(text):
        return "zh"
    return "en"


def _normalize_lang(language: Optional[str]) -> str:
    if not language:
        return "en"
    return str(language).strip().lower().split("-", 1)[0]


def _count_latin_tokens(text: str) -> int:
    return len(_LATIN_TOKEN.findall(text))


def _token_has_word_content(s: str) -> bool:
    if not s or not s.strip():
        return False
    return bool(
        _LATIN_TOKEN.search(s)
        or _RE_KANA.search(s)
        or _RE_HANGUL.search(s)
        or _RE_HAN.search(s)
    )


def _count_japanese_words(text: str) -> int:
    seg = _get_tiny_segmenter()
    try:
        toks = seg.tokenize(text)
    except Exception:
        logger.debug("TinySegmenter failed; falling back to latin token count", exc_info=True)
        return _count_latin_tokens(text)
    return sum(1 for t in toks if _token_has_word_content(t))


def _count_chinese_words(text: str) -> int:
    import jieba

    logging.getLogger("jieba").setLevel(logging.ERROR)
    try:
        toks = jieba.lcut(text, cut_all=False)
    except Exception:
        logger.debug("jieba.lcut failed; falling back to latin token count", exc_info=True)
        return _count_latin_tokens(text)
    return sum(1 for w in toks if _token_has_word_content(w))


def _count_korean_words(text: str) -> int:
    # Written Korean: words separated by spaces (and occasional Latin tokens).
    parts = re.split(r"\s+", text.strip())
    n = 0
    for p in parts:
        if not p:
            continue
        if _LATIN_TOKEN.fullmatch(p):
            n += 1
        elif _RE_HANGUL.search(p):
            n += 1
        elif _LATIN_TOKEN.search(p):
            n += len(_LATIN_TOKEN.findall(p))
        elif _RE_HAN.search(p) or _RE_KANA.search(p):
            n += 1
        else:
            n += 1
    return n


def count_words(text: str, *, language: Optional[str] = None) -> int:
    if not text or not str(text).strip():
        return 0
    raw = str(text)
    lang = _normalize_lang(language)
    if lang == "auto":
        lang = "en"

    # No CJK / Hangul: fast Latin-style count (all Whisper languages except ja/zh/ko)
    if not (_RE_HAN.search(raw) or _RE_KANA.search(raw) or _RE_HANGUL.search(raw)):
        return _count_latin_tokens(raw)

    # Mostly ASCII letters (e.g. English output while transcription is ja): Latin tokens
    non_ws = len(re.sub(r"\s+", "", raw))
    if non_ws == 0:
        return 0
    ascii_letters = sum(1 for c in raw if c.isascii() and c.isalpha())
    if ascii_letters / max(non_ws, 1) >= 0.75:
        return _count_latin_tokens(raw)

    if lang not in ("ja", "zh", "ko"):
        lang = _infer_language(raw)

    if lang == "ja":
        return _count_japanese_words(raw)
    if lang == "zh":
        return _count_chinese_words(raw)
    if lang == "ko":
        return _count_korean_words(raw)
    return _count_latin_tokens(raw)
