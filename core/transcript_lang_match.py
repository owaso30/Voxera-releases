"""
転写テキストと Whisper 設定言語の大まかな一致判定・initial prompt 用バイアス。

辞書が空でも付与し、長尺チャンクでの別言語幻覚を抑える。校正では「明らかに別スクリプト」
のとき欧文向け整形に回さないために使う。
"""
from __future__ import annotations

import re

# Whisper prompt は短く保つ（トークン上限）。SUPPORTED_LANGUAGES と対応。意味は維持。
_WHISPER_LANGUAGE_BIAS: dict[str, str] = {
    "en": "English only, verbatim.",
    "ja": "日本語で逐語のみ。追記・Q&A的説明は禁止。固名は英表記可。",
    "zh": "仅用中文，逐字转写。",
    "ko": "한국어만 받아쓰기.",
    "de": "Nur Deutsch transkribieren.",
    "fr": "Français uniquement.",
    "es": "Solo español.",
    "pt": "Apenas português.",
    "ru": "Только русский.",
}

_JA_KANA_KANJI = re.compile(r"[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF]")
_ZH_HAN = re.compile(r"[\u4E00-\u9FFF]")
_HANGUL = re.compile(r"[\uAC00-\uD7AF]")
_CYRILLIC = re.compile(r"[\u0400-\u04FF]")
_LATIN = re.compile(r"[A-Za-zÀ-ÿ]")
# 日本語・中国語・ハングル・キリル（ラテン以外で幻覚しやすいもの）
_NON_LATIN_SCRIPTS = re.compile(
    r"[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF\u0400-\u04FF]",
)


def whisper_language_bias_line(whisper_code: str | None) -> str:
    """辞書・画面語が空でも付与する短い initial prompt。未対応コードは英語バイアス。"""
    if not whisper_code:
        return ""
    code = str(whisper_code).strip().lower()
    if code.startswith("zh"):
        return _WHISPER_LANGUAGE_BIAS["zh"]
    return _WHISPER_LANGUAGE_BIAS.get(code, _WHISPER_LANGUAGE_BIAS["en"])


def transcript_plausible_for_language(lang_code: str | None, text: str) -> bool:
    """設定言語と本文のスクリプトが大まかに一致するか（幻覚・混線の検出用）。

    厳密な言語同定ではなく、「明らかに別系統の文字だけ」のとき False。
    """
    t = (text or "").strip()
    if not t:
        return False
    lc = (lang_code or "en").lower()
    if lc.startswith("zh"):
        return bool(_ZH_HAN.search(t))
    if lc == "ja":
        return bool(_JA_KANA_KANJI.search(t))
    if lc == "ko":
        if bool(_HANGUL.search(t)):
            return True
        if bool(_LATIN.search(t)):
            return True
        # 日・中の文字のみ（ハングルなし）は韓国語向けとして不自然
        if re.search(r"[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF]", t):
            return False
        return True
    if lc == "ru":
        has_cyr = bool(_CYRILLIC.search(t))
        has_lat = bool(_LATIN.search(t))
        has_cjk_hang = bool(
            re.search(r"[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]", t),
        )
        if has_cjk_hang and not has_cyr:
            return False
        return has_cyr or has_lat
    if lc in ("en", "de", "fr", "es", "pt"):
        has_lat = bool(_LATIN.search(t))
        # 欧文設定なのにラテン文字が無く、かつ日中韩キリル等だけ → 別言語幻覚
        if _NON_LATIN_SCRIPTS.search(t) and not has_lat:
            return False
        return True
    return True


def transcript_script_matches_for_live_inject(lang_code: str | None, text: str) -> bool:
    """ライブ注入で raw を優先するかの一部条件。旧 _has_script_for_language と同等の厳しさ。

    ko はハングルがあるときのみ True（欧文のみの raw は「一致」とみなさない）。
    """
    t = (text or "").strip()
    if not t:
        return False
    lc = (lang_code or "en").lower()
    if lc.startswith("zh"):
        return bool(_ZH_HAN.search(t))
    if lc == "ja":
        return bool(_JA_KANA_KANJI.search(t))
    if lc == "ko":
        return bool(_HANGUL.search(t))
    return True
