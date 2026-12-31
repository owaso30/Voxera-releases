"""認識結果をひらがな化し、OS 標準 IME へローマ字キーで流し込む。

KEYEVENTF_UNICODE は IME を迂回するため使わない。失敗時は呼び出し側が Ctrl+V へ戻す。
"""
from __future__ import annotations

import ctypes
import logging
import os
import re
import time
import unicodedata
import uuid
from ctypes import wintypes
from typing import Any

logger = logging.getLogger(__name__)

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004  # 使わない。IME をバイパスするため明示。
INPUT_KEYBOARD = 1
VK_SPACE = 0x20
VK_SHIFT = 0x10
VK_ESCAPE = 0x1B
VK_CONVERT = 0x1C  # 変換。実測で IME OFF→ON、既に ON でもトグルしない。
VK_1 = 0x31
VK_OEM_COMMA = 0xBC
VK_OEM_PERIOD = 0xBE
VK_OEM_MINUS = 0xBD
VK_OEM_2 = 0xBF  # US/実測環境で Shift+/ → ?
WM_IME_CONTROL = 0x0283
WM_INPUTLANGCHANGEREQUEST = 0x0050
IMC_GETCONVERSIONMODE = 0x0001
IMC_SETCONVERSIONMODE = 0x0002
IMC_GETOPENSTATUS = 0x0005
IMC_SETOPENSTATUS = 0x0006
IME_CMODE_NATIVE = 0x0001
IME_CMODE_KATAKANA = 0x0002
IME_CMODE_FULLSHAPE = 0x0008
IME_CMODE_ROMAN = 0x0010
SMTO_ABORTIFHUNG = 0x0002
_IME_MSG_TIMEOUT_MS = 250
_MODIFIER_VKS = (0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5)
_MODIFIER_WAIT_SEC = 1.0
_LAYOUT_WAIT_SEC = 0.45
_LAYOUT_POLL_SEC = 0.02

_LATIN_RE = re.compile(r"[A-Za-z]")
_KANJI_RE = re.compile(r"[\u4e00-\u9fff]")
_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_ROMAJI_OK_RE = re.compile(r"^[a-z0-9\-\.,?!]+$")
_KEY_DOWN_SEC = 0.012
_KEY_UP_SEC = 0.012
_IME_RETRY_WAITS_SEC = (0.08, 0.12, 0.18)
_SPACE_WAIT_SEC = 0.06
# 実測 (MS-IME, 12ms/40ms とも同じ): 未確定は 91 文字まで保持。92 文字から一部確定と欠落。
# 句点も 1 文字として数える。間隔を広げても上限は上がらなかった。
_IME_MAX_COMPOSITION_CHARS = 91
# 実用上限。これを超える本文は IME 流し込みせず貼り付けへ戻す。
_IME_MAX_SOURCE_CHARS = 300
_IME_SETTLE_POLL_SEC = 0.05
_IME_SETTLE_STABLE_POLLS = 4
_IME_SETTLE_TIMEOUT_SEC = 2.0
MAPVK_VK_TO_VSC = 0
LANG_JAPANESE = 0x11
GA_ROOT = 2
GCS_COMPREADSTR = 0x0001
GCS_COMPSTR = 0x0008
WM_GETTEXTLENGTH = 0x000E
_IME_UI_CLASS_RE = re.compile(r"ime|cicero|msctfime|candidate", re.I)
_IME_UI_PROCESS_NAMES = frozenset({"textinputhost.exe", "ctfmon.exe"})

_IFE_CLSID = "{46B73C9C-0E62-41EE-86C0-2F8997777F48}"
_IFE_IID = "{019F7152-E6DB-11D0-83C3-00C04FDDB82E}"
_ife_probe: dict[str, Any] | None = None

IME_SEND_UNSENT = "unsent"
IME_SEND_PARTIAL = "partial_or_unknown"
IME_SEND_CONFIRMED = "confirmed"
_ime_send_status = IME_SEND_UNSENT
_ime_lock: dict[str, int] | None = None
_ime_diag_recording_id = ""
_ime_need_stable_confirm = True
_ime_skip_fallback_paste = False
_ime_feed_active = False

_IME_PROTECTED_SPAN_RE = re.compile(
    r"https?://[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%\-]+"
    r"|[A-Za-z][A-Za-z0-9]*(?:[+\-_.][A-Za-z0-9]+)*(?:[ ][A-Za-z][A-Za-z0-9]*(?:[+\-_.][A-Za-z0-9]+)*)*"
    r"|\d+(?:-\d+)+"
    r"|\d{1,3}(?:,\d{3})+(?:\.\d+)?[A-Za-z]{0,4}"
    r"|\d+(?:\.\d+)?[A-Za-z]{0,4}"
)
_STABLE_CONFIRM_POLLS = 3
_STABLE_CONFIRM_SEC = 0.02
_VOWELS = frozenset("aeiou")

_YOON: dict[str, str] = {
    "きゃ": "kya",
    "きぃ": "kyi",
    "きゅ": "kyu",
    "きぇ": "kye",
    "きょ": "kyo",
    "ぎゃ": "gya",
    "ぎぃ": "gyi",
    "ぎゅ": "gyu",
    "ぎぇ": "gye",
    "ぎょ": "gyo",
    "しゃ": "sha",
    "しぃ": "syi",
    "しゅ": "shu",
    "しぇ": "she",
    "しょ": "sho",
    "じゃ": "ja",
    "じぃ": "jyi",
    "じゅ": "ju",
    "じぇ": "je",
    "じょ": "jo",
    "ちゃ": "cha",
    "ちぃ": "tyi",
    "ちゅ": "chu",
    "ちぇ": "che",
    "ちょ": "cho",
    "ぢゃ": "dya",
    "ぢぃ": "dyi",
    "ぢゅ": "dyu",
    "ぢぇ": "dye",
    "ぢょ": "dyo",
    "にゃ": "nya",
    "にぃ": "nyi",
    "にゅ": "nyu",
    "にぇ": "nye",
    "にょ": "nyo",
    "ひゃ": "hya",
    "ひぃ": "hyi",
    "ひゅ": "hyu",
    "ひぇ": "hye",
    "ひょ": "hyo",
    "びゃ": "bya",
    "びぃ": "byi",
    "びゅ": "byu",
    "びぇ": "bye",
    "びょ": "byo",
    "ぴゃ": "pya",
    "ぴぃ": "pyi",
    "ぴゅ": "pyu",
    "ぴぇ": "pye",
    "ぴょ": "pyo",
    "みゃ": "mya",
    "みぃ": "myi",
    "みゅ": "myu",
    "みぇ": "mye",
    "みょ": "myo",
    "りゃ": "rya",
    "りぃ": "ryi",
    "りゅ": "ryu",
    "りぇ": "rye",
    "りょ": "ryo",
    "ふぁ": "fa",
    "ふぃ": "fi",
    "ふぇ": "fe",
    "ふぉ": "fo",
    "てぃ": "thi",
    "でぃ": "dhi",
    "うぃ": "wi",
    "うぇ": "we",
    "うぉ": "who",
    "ゔぁ": "va",
    "ゔぃ": "vi",
    "ゔぇ": "ve",
    "ゔぉ": "vo",
    "ゔゅ": "vyu",
}

_BASE: dict[str, str] = {
    "あ": "a",
    "い": "i",
    "う": "u",
    "え": "e",
    "お": "o",
    "か": "ka",
    "き": "ki",
    "く": "ku",
    "け": "ke",
    "こ": "ko",
    "が": "ga",
    "ぎ": "gi",
    "ぐ": "gu",
    "げ": "ge",
    "ご": "go",
    "さ": "sa",
    "し": "shi",
    "す": "su",
    "せ": "se",
    "そ": "so",
    "ざ": "za",
    "じ": "ji",
    "ず": "zu",
    "ぜ": "ze",
    "ぞ": "zo",
    "た": "ta",
    "ち": "chi",
    "つ": "tsu",
    "て": "te",
    "と": "to",
    "だ": "da",
    "ぢ": "di",
    "づ": "du",
    "で": "de",
    "ど": "do",
    "な": "na",
    "に": "ni",
    "ぬ": "nu",
    "ね": "ne",
    "の": "no",
    "は": "ha",
    "ひ": "hi",
    "ふ": "fu",
    "へ": "he",
    "ほ": "ho",
    "ば": "ba",
    "び": "bi",
    "ぶ": "bu",
    "べ": "be",
    "ぼ": "bo",
    "ぱ": "pa",
    "ぴ": "pi",
    "ぷ": "pu",
    "ぺ": "pe",
    "ぽ": "po",
    "ま": "ma",
    "み": "mi",
    "む": "mu",
    "め": "me",
    "も": "mo",
    "や": "ya",
    "ゆ": "yu",
    "よ": "yo",
    "ら": "ra",
    "り": "ri",
    "る": "ru",
    "れ": "re",
    "ろ": "ro",
    "わ": "wa",
    "ゐ": "wyi",
    "ゑ": "wye",
    "を": "wo",
    "ゔ": "vu",
    "ぁ": "xa",
    "ぃ": "xi",
    "ぅ": "xu",
    "ぇ": "xe",
    "ぉ": "xo",
    "ゃ": "xya",
    "ゅ": "xyu",
    "ょ": "xyo",
    "ゎ": "xwa",
    "ゕ": "xka",
    "ゖ": "xke",
    "、": ",",
    "。": ".",
    "ー": "-",
    "　": " ",
    " ": " ",
}

_CONSONANTS = frozenset("bcdfghjklmpqrstvwxyz")


class KEYBDINPUT(ctypes.Structure):
    _fields_ = (
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    )


class MOUSEINPUT(ctypes.Structure):
    _fields_ = (
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    )


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = (
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    )


class INPUTUNION(ctypes.Union):
    _fields_ = (("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT))


class INPUT(ctypes.Structure):
    _fields_ = (("type", wintypes.DWORD), ("union", INPUTUNION))


class RECT(ctypes.Structure):
    _fields_ = (
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    )


class GUITHREADINFO(ctypes.Structure):
    _fields_ = (
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", RECT),
    )


def kata_to_hira(text: str) -> str:
    try:
        import jaconv

        return jaconv.kata2hira(text)
    except Exception:
        out: list[str] = []
        for ch in text:
            o = ord(ch)
            if 0x30A1 <= o <= 0x30F6:
                out.append(chr(o - 0x60))
            else:
                out.append(ch)
        return "".join(out)


def probe_ifelanguage() -> dict[str, Any]:
    """IFELanguage の生成可否と実 GetPhonetic を一度だけ実測する。"""
    global _ife_probe
    if _ife_probe is not None:
        return dict(_ife_probe)
    try:
        from core.ife_language import probe_ife_language

        result = probe_ife_language()
    except Exception as e:
        result = {
            "created": False,
            "get_phonetic": False,
            "error": str(e),
            "sample": "",
            "elapsed_ms": 0.0,
        }
    _ife_probe = result
    logger.info(
        "ifelanguage probe created=%s phonetic=%s ms=%s err=%s",
        result.get("created"),
        result.get("get_phonetic"),
        result.get("elapsed_ms"),
        result.get("error"),
    )
    return dict(result)


def ime_send_status() -> str:
    return _ime_send_status


def _set_ime_send_status(status: str) -> None:
    global _ime_send_status
    _ime_send_status = status


def begin_ime_diag_session(recording_id: str | None = None) -> str:
    """録音単位の診断 ID を開始する。本文は既定ログに出さない。"""
    global _ime_diag_recording_id, _ime_need_stable_confirm, _ime_skip_fallback_paste
    _ime_diag_recording_id = (recording_id or "").strip() or uuid.uuid4().hex[:12]
    _ime_need_stable_confirm = True
    _ime_skip_fallback_paste = False
    _set_ime_send_status(IME_SEND_UNSENT)
    _ime_diag("session_begin")
    return _ime_diag_recording_id


def _mark_target_changed() -> None:
    global _ime_skip_fallback_paste
    _ime_skip_fallback_paste = True
    _ime_diag("target_changed")


def _ime_diag_enabled() -> bool:
    flag = (os.environ.get("VOXERA_IME_DIAG") or "").strip().lower()
    return flag in ("1", "true", "yes", "on")


def _ime_diag(event: str, **fields: Any) -> None:
    if not _ime_diag_enabled() and event not in (
        "fail",
        "clipboard_fail",
        "target_changed",
        "partial",
    ):
        logger.debug("ime diag id=%s event=%s", _ime_diag_recording_id or "-", event)
        return
    safe: dict[str, Any] = {}
    body_ok = (os.environ.get("VOXERA_IME_DIAG_BODY") or "").strip() in ("1", "true", "yes")
    for key, value in fields.items():
        if key in ("text", "body", "romaji", "span", "clipboard") and not body_ok:
            safe[f"{key}_len"] = len(str(value or ""))
            continue
        safe[key] = value
    logger.info(
        "ime diag id=%s event=%s %s",
        _ime_diag_recording_id or "-",
        event,
        " ".join(f"{k}={v}" for k, v in safe.items()),
    )


_IKU_KEEP_BEFORE_RE = re.compile(r"(?:に|へ|まで|から|て|[0-9]|[A-Za-z])$")


def _rewrite_ime_reading_surface(src: str, *, prefix: str = "") -> str:
    """pykakasi が文脈を見ずに誤読する表記を、IME 用の読みへ寄せる。"""
    text = src or ""
    if not text:
        return ""
    # 漢字の「今日は」「今晚は」は日付・夜の意味。挨拶のかな表記は触らない。
    text = text.replace("今日は", "きょうは").replace("今晚は", "こんばんは")
    lead = prefix or ""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text.startswith("行っ", i):
            before = lead + text[:i]
            prev = before[-1] if before else ""
            prev_kanji = bool(prev and _KANJI_RE.match(prev))
            keep_iku = bool(_IKU_KEEP_BEFORE_RE.search(before))
            if (not prev_kanji) and (not keep_iku):
                out.append("おこなっ")
                i += 2
                continue
        out.append(text[i])
        i += 1
    return "".join(out)


def _nfkc_compact(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").replace(" ", "").replace("\u3000", "")


def _restore_protected_spans(original: str, phonetic: str) -> str | None:
    """IFE 読みの全角英数字を原文 span に戻して再結合する。照合失敗なら None。"""
    orig = original or ""
    phon = phonetic or ""
    if not orig:
        return ""
    if not _IME_PROTECTED_SPAN_RE.search(orig):
        converted = kata_to_hira(phon)
        if _KANJI_RE.search(converted):
            return None
        return converted

    out: list[str] = []
    i = 0
    j = 0
    n = len(orig)
    while i < n:
        match = _IME_PROTECTED_SPAN_RE.match(orig, i)
        if match:
            span = match.group(0)
            target = _nfkc_compact(span)
            acc = ""
            j2 = j
            while j2 < len(phon) and _nfkc_compact(acc) != target:
                acc += phon[j2]
                j2 += 1
            if _nfkc_compact(acc) != target:
                return None
            out.append(span)
            i = match.end()
            j = j2
            continue
        next_match = _IME_PROTECTED_SPAN_RE.search(orig, i)
        end = next_match.start() if next_match else n
        if next_match:
            target = _nfkc_compact(next_match.group(0))
            found = None
            for k in range(j, len(phon) + 1):
                rest = phon[k:]
                acc = ""
                for ch in rest:
                    acc += ch
                    if _nfkc_compact(acc) == target:
                        found = k
                        break
                    if len(_nfkc_compact(acc)) > len(target):
                        break
                if found is not None:
                    break
            if found is None:
                return None
            piece = kata_to_hira(phon[j:found])
            if _KANJI_RE.search(piece):
                return None
            out.append(piece)
            j = found
        else:
            piece = kata_to_hira(phon[j:])
            if _KANJI_RE.search(piece):
                return None
            out.append(piece)
            j = len(phon)
        i = end
    converted = "".join(out)
    if _KANJI_RE.search(converted):
        return None
    return converted


def _ife_hiragana(
    src: str,
    *,
    context: str | None = None,
    span_start: int | None = None,
    span_len: int | None = None,
) -> str:
    try:
        from core.ife_language import ife_get_phonetic
    except Exception:
        return ""
    try:
        if context is not None and span_start is not None and span_len is not None:
            phonetic = ife_get_phonetic(context, start=int(span_start) + 1, length=int(span_len))
            original = src
        else:
            phonetic = ife_get_phonetic(src, start=1, length=-1)
            original = src
        if not phonetic:
            return ""
        restored = _restore_protected_spans(original, phonetic)
        return restored or ""
    except Exception as e:
        logger.debug("IFELanguage reading failed: %s", e)
        return ""


def _pykakasi_hiragana(src: str) -> str:
    converted = ""
    try:
        from core.dictionary import _ja_hiragana_reading

        converted = _ja_hiragana_reading(src) or ""
    except Exception as e:
        logger.debug("pykakasi hiragana failed: %s", e)
        converted = ""
    if not converted:
        converted = kata_to_hira(src)
    converted = kata_to_hira(converted)
    if converted and _IME_PROTECTED_SPAN_RE.search(src):
        restored = _restore_protected_spans(src, converted)
        if restored:
            converted = restored
    if _KANJI_RE.search(converted):
        return ""
    return converted


def to_hiragana(
    text: str,
    *,
    context: str | None = None,
    span_start: int | None = None,
    span_len: int | None = None,
) -> str:
    """漢字かな交じりをひらがなへ。IFELanguage を優先し、失敗時は pykakasi。"""
    src = unicodedata.normalize("NFKC", text or "")
    if not src:
        return ""
    ctx = unicodedata.normalize("NFKC", context) if context else None
    prefix = ""
    if ctx and span_start is not None:
        prefix = ctx[: max(0, int(span_start))]
    # 文脈付き IFE は原文のまま渡し、距離の「行った」を保つ。
    if ctx and span_start is not None and span_len is not None:
        converted = _ife_hiragana(
            src,
            context=ctx,
            span_start=span_start,
            span_len=span_len,
        )
        if converted:
            _ime_diag("reading", source="ifelanguage_span", text=src)
            return converted
        rewritten = _rewrite_ime_reading_surface(src, prefix=prefix)
        converted = _pykakasi_hiragana(rewritten)
        _ime_diag("reading", source="pykakasi_span", text=src, ok=bool(converted))
        return converted
    src = _rewrite_ime_reading_surface(src)
    if not _KANJI_RE.search(src) and not _IME_PROTECTED_SPAN_RE.search(src):
        converted = kata_to_hira(src)
        if converted and not _KANJI_RE.search(converted):
            return converted
    converted = _ife_hiragana(src)
    if converted:
        _ime_diag("reading", source="ifelanguage", text=src)
        return converted
    converted = _pykakasi_hiragana(src)
    _ime_diag("reading", source="pykakasi", text=src, ok=bool(converted))
    return converted


def _next_mora_romaji(text: str, index: int) -> str:
    if index >= len(text):
        return ""
    pair = text[index : index + 2]
    if pair in _YOON:
        return _YOON[pair]
    return _BASE.get(text[index], "")


def hira_to_romaji(text: str) -> str | None:
    """ひらがなを IME 向けローマ字キー列へ。変換不能なら None。"""
    src = kata_to_hira(unicodedata.normalize("NFKC", text or ""))
    if src == "":
        return ""
    out: list[str] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch == "っ":
            nxt = _next_mora_romaji(src, i + 1)
            if nxt and nxt[0] in _CONSONANTS:
                out.append(nxt[0])
            else:
                out.append("xtu")
            i += 1
            continue
        if ch == "ん":
            out.append("nn")
            i += 1
            continue
        pair = src[i : i + 2]
        if pair in _YOON:
            out.append(_YOON[pair])
            i += 2
            continue
        if ch in _BASE:
            out.append(_BASE[ch])
            i += 1
            continue
        if ch.isdigit():
            out.append(ch)
            i += 1
            continue
        if ch in ".,-":
            out.append(ch)
            i += 1
            continue
        if ch in "?!":
            out.append(ch)
            i += 1
            continue
        if ch in " \t\u3000":
            i += 1
            continue
        return None
    roma = "".join(out)
    if roma and not _ROMAJI_OK_RE.match(roma):
        return None
    return roma


def _normalize_ime_source(text: str) -> str:
    """IME 向けに空白を除く。日本語文のフィラー除去跡スペースで全体失敗しないようにする。"""
    src = unicodedata.normalize("NFKC", text or "")
    src = src.replace("\u3000", " ")
    return re.sub(r"[ \t]+", "", src)


def needs_paste_fallback(text: str) -> bool:
    src = text or ""
    if not src.strip():
        return True
    if len(src) > _IME_MAX_SOURCE_CHARS:
        return True
    if _LATIN_RE.search(src):
        return True
    if "\n" in src or "\r" in src or "\t" in src:
        return True
    if not _KANA_RE.search(src) and not _KANJI_RE.search(src):
        return True
    return False


def prepare_romaji_keys(text: str) -> str | None:
    src = text or ""
    if "\n" in src or "\r" in src or "\t" in src:
        return None
    normalized = _normalize_ime_source(src)
    if needs_paste_fallback(normalized):
        return None
    hira = to_hiragana(normalized)
    if not hira:
        return None
    hira = _normalize_ime_source(hira)
    if _LATIN_RE.search(hira):
        return None
    return hira_to_romaji(hira)


def prepare_ime_romaji(text: str) -> str | None:
    """全文を 1 回の未確定入力にするローマ字。上限超過や変換不能なら None。"""
    src = text or ""
    if "\n" in src or "\r" in src or "\t" in src:
        return None
    roma = prepare_romaji_keys(src)
    if not roma:
        return None
    hira = to_hiragana(_normalize_ime_source(src))
    if not hira:
        return None
    hira = _normalize_ime_source(hira)
    if not hira or len(hira) > _IME_MAX_COMPOSITION_CHARS:
        return None
    return roma


def _scan_for_vk(vk: int) -> int:
    try:
        return int(ctypes.windll.user32.MapVirtualKeyW(int(vk), MAPVK_VK_TO_VSC) or 0)
    except Exception:
        return 0


def _send_vk_edge(vk: int, *, keyup: bool) -> None:
    extra = ctypes.c_size_t(0)
    flags = KEYEVENTF_KEYUP if keyup else 0
    scan = _scan_for_vk(vk)
    inp = INPUT(
        type=INPUT_KEYBOARD,
        union=INPUTUNION(ki=KEYBDINPUT(vk, scan, flags, 0, extra)),
    )
    sent = ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    if sent != 1:
        raise OSError("SendInput failed")


def _send_vk(vk: int) -> None:
    """1キーを KEY_DOWN → 待機 → KEY_UP → 待機の順で送る。"""
    _send_vk_edge(vk, keyup=False)
    time.sleep(_KEY_DOWN_SEC)
    _send_vk_edge(vk, keyup=True)
    time.sleep(_KEY_UP_SEC)


def _send_shifted_vk(vk: int) -> None:
    _send_vk_edge(VK_SHIFT, keyup=False)
    time.sleep(_KEY_DOWN_SEC)
    _send_vk(vk)
    _send_vk_edge(VK_SHIFT, keyup=True)
    time.sleep(_KEY_UP_SEC)


def _vk_for_romaji_char(ch: str) -> tuple[int, bool] | None:
    if "a" <= ch <= "z":
        return ord(ch.upper()), False
    if "0" <= ch <= "9":
        return ord(ch), False
    if ch == ",":
        return VK_OEM_COMMA, False
    if ch == ".":
        return VK_OEM_PERIOD, False
    if ch == "-":
        return VK_OEM_MINUS, False
    if ch == "?":
        return VK_OEM_2, True
    if ch == "!":
        return VK_1, True
    return None


def _window_class_name(hwnd: int) -> str:
    if not hwnd:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(256)
        ctypes.windll.user32.GetClassNameW(int(hwnd), buf, 256)
        return buf.value or ""
    except Exception:
        return ""


def _window_root(hwnd: int) -> int:
    if not hwnd:
        return 0
    try:
        root = int(ctypes.windll.user32.GetAncestor(int(hwnd), GA_ROOT) or 0)
        return root or int(hwnd)
    except Exception:
        return int(hwnd)


def _window_pid(hwnd: int) -> int:
    if not hwnd:
        return 0
    try:
        pid = wintypes.DWORD(0)
        ctypes.windll.user32.GetWindowThreadProcessId(int(hwnd), ctypes.byref(pid))
        return int(pid.value or 0)
    except Exception:
        return 0


def _process_image_name(pid: int) -> str:
    if not pid:
        return ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(260)
        buf = ctypes.create_unicode_buffer(260)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            path = buf.value or ""
            return path.rsplit("\\", 1)[-1].lower()
        return ""
    except Exception:
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _is_ime_related_hwnd(hwnd: int) -> bool:
    """候補ウィンドウや TextInputHost は入力対象の一部として扱う。"""
    if not hwnd:
        return False
    cls = _window_class_name(hwnd)
    if cls and _IME_UI_CLASS_RE.search(cls):
        return True
    return _process_image_name(_window_pid(hwnd)) in _IME_UI_PROCESS_NAMES


def _ime_progress_hwnd() -> int:
    locked = int((_ime_lock or {}).get("hwnd") or 0)
    if locked:
        return locked
    return _focused_target_hwnd()


def _read_imm_composition(target: int) -> tuple[bool, str]:
    """IMM で未確定文字列を読む。(観測できたか, 文字列)。TSF で空なら観測不能。"""
    if not target:
        return False, ""
    try:
        imm32 = ctypes.windll.imm32
        himc = imm32.ImmGetContext(int(target))
        if not himc:
            return False, ""
        try:
            for index in (GCS_COMPSTR, GCS_COMPREADSTR):
                nbytes = int(imm32.ImmGetCompositionStringW(himc, int(index), None, 0) or 0)
                if nbytes < 0:
                    return False, ""
                if nbytes > 0:
                    buf = ctypes.create_unicode_buffer(nbytes // 2 + 2)
                    imm32.ImmGetCompositionStringW(himc, int(index), buf, nbytes)
                    text = buf.value or ""
                    if text:
                        return True, text
            return True, ""
        finally:
            imm32.ImmReleaseContext(int(target), himc)
    except Exception:
        return False, ""


def _ime_progress_snapshot() -> tuple[int, str]:
    """確定文字数と未確定文字列。取得できない項目は空で返す。"""
    target = _ime_progress_hwnd()
    if not target:
        return 0, ""
    text_len = 0
    try:
        text_len = int(
            ctypes.windll.user32.SendMessageW(int(target), WM_GETTEXTLENGTH, 0, 0) or 0
        )
    except Exception:
        text_len = 0
    _observable, comp = _read_imm_composition(target)
    return text_len, comp


def _wait_for_ime_settle(timeout_sec: float = _IME_SETTLE_TIMEOUT_SEC) -> None:
    """Space 変換後、未確定文字列が安定するまで待つ。実測では長い文で約 0.7〜0.9 秒かかった。"""
    deadline = time.monotonic() + max(0.2, float(timeout_sec))
    last: tuple[int, str] | None = None
    stable = 0
    while time.monotonic() < deadline:
        snap = _ime_progress_snapshot()
        if snap == last:
            stable += 1
            if stable >= _IME_SETTLE_STABLE_POLLS:
                return
        else:
            stable = 0
            last = snap
        time.sleep(_IME_SETTLE_POLL_SEC)
        try:
            msg = wintypes.MSG()
            user32 = ctypes.windll.user32
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            pass


def _romaji_first_mora_len(romaji: str) -> int:
    src = romaji or ""
    if not src:
        return 0
    if src.startswith("nn"):
        return 2
    for i, ch in enumerate(src):
        if ch in _VOWELS:
            return i + 1
        if ch in ".,-?!":
            return i + 1
    return min(2, len(src))


def _observe_first_mora(baseline: tuple[int, str]) -> str:
    """最初の完全モーラ後の合成を観測する。IMM/TSF で読めないときは中断しない。"""
    snap = (0, "")
    observable = False
    for _ in range(4):
        target = _ime_progress_hwnd()
        observable, comp = _read_imm_composition(target)
        snap = _ime_progress_snapshot()
        if comp:
            snap = (snap[0], comp)
            break
        time.sleep(0.015)
    _ime_diag(
        "first_mora",
        base_len=baseline[0],
        now_len=snap[0],
        comp_len=len(snap[1] or ""),
        observable=int(bool(observable)),
    )
    if snap[1]:
        return "composing"
    # 合成が空でも、IME 自体は動いて未確定の「こ」を出していることがある。
    # ImmGetContext 失敗や TSF で読めないときは送信を止めない。
    return "unobserved"


def send_romaji_keys(romaji: str) -> bool:
    """ローマ字キーだけ送り、Space 変換はしない。"""
    if not romaji or not _ROMAJI_OK_RE.match(romaji):
        return False
    try:
        baseline = _ime_progress_snapshot()
        mora_at = _romaji_first_mora_len(romaji)
        sent = 0
        observed = False
        for ch in romaji:
            if not _ensure_locked_target_alive():
                _mark_target_changed()
                if sent:
                    _set_ime_send_status(IME_SEND_PARTIAL)
                return False
            mapped = _vk_for_romaji_char(ch)
            if mapped is None:
                return False
            vk, shifted = mapped
            if vk == VK_SPACE:
                return False
            if shifted:
                _send_shifted_vk(vk)
            else:
                _send_vk(vk)
            sent += 1
            if sent:
                _set_ime_send_status(IME_SEND_PARTIAL)
            if (not observed) and sent >= mora_at:
                observed = True
                state = _observe_first_mora(baseline)
                # 合成観測できない／未確定のままなら送信を続ける。
                # 確定済みと誤判定して止めると「こ」だけ残る。
                if state == "composing":
                    _ime_diag("first_mora_ok", reason="composing")
                elif state != "unobserved":
                    _ime_diag("first_mora_ok", reason=state)
        return True
    except Exception as e:
        logger.warning("romaji key send failed: %s", e)
        if _ime_send_status != IME_SEND_UNSENT:
            _set_ime_send_status(IME_SEND_PARTIAL)
        return False


def send_romaji_then_space(
    romaji: str,
    *,
    space_wait_sec: float = _SPACE_WAIT_SEC,
) -> bool:
    if not romaji or not _ROMAJI_OK_RE.match(romaji):
        return False
    body = romaji
    trail = ""
    # 実測: 変換後に ? を送ると MS-IME が未確定を確定する。
    # ? は Space 前の未確定文字列に含め、確定トリガーにしない。
    while body and body[-1] == "!":
        trail = body[-1] + trail
        body = body[:-1]
    if not body:
        return False
    try:
        if not send_romaji_keys(body):
            return False
        time.sleep(max(0.0, float(space_wait_sec)))
        _send_vk(VK_SPACE)
        _wait_for_ime_settle()
        for ch in trail:
            mapped = _vk_for_romaji_char(ch)
            if mapped is None:
                return False
            vk, shifted = mapped
            if shifted:
                _send_shifted_vk(vk)
            else:
                _send_vk(vk)
        if trail:
            _wait_for_ime_settle(0.6)
        return True
    except Exception as e:
        logger.warning("romaji send failed: %s", e)
        return False


def _focused_target_hwnd() -> int:
    """前面ウィンドウではなく、実際にキーを受け取るフォーカス HWND を返す。"""
    user32 = ctypes.windll.user32
    fg = int(user32.GetForegroundWindow() or 0)
    if not fg:
        return 0
    pid = wintypes.DWORD(0)
    tid = int(user32.GetWindowThreadProcessId(fg, ctypes.byref(pid)) or 0)
    if tid:
        info = GUITHREADINFO()
        info.cbSize = ctypes.sizeof(GUITHREADINFO)
        if user32.GetGUIThreadInfo(tid, ctypes.byref(info)):
            focus = int(info.hwndFocus or 0)
            if focus:
                return focus
    return fg


def _ime_control(ime_hwnd: int, cmd: int, value: int = 0) -> int | None:
    user32 = ctypes.windll.user32
    result = ctypes.c_size_t(0)
    sent = user32.SendMessageTimeoutW(
        int(ime_hwnd),
        WM_IME_CONTROL,
        int(cmd),
        int(value),
        SMTO_ABORTIFHUNG,
        _IME_MSG_TIMEOUT_MS,
        ctypes.byref(result),
    )
    if not sent:
        return None
    return int(result.value)


def _read_ime_open_and_mode(target: int, ime_hwnd: int) -> tuple[int | None, int | None]:
    imm32 = ctypes.windll.imm32
    himc = imm32.ImmGetContext(int(target))
    if himc:
        try:
            open_status = int(imm32.ImmGetOpenStatus(himc) or 0)
            conv = wintypes.DWORD(0)
            sentence = wintypes.DWORD(0)
            if imm32.ImmGetConversionStatus(himc, ctypes.byref(conv), ctypes.byref(sentence)):
                return open_status, int(conv.value)
            return open_status, _ime_control(ime_hwnd, IMC_GETCONVERSIONMODE, 0)
        finally:
            imm32.ImmReleaseContext(int(target), himc)
    return (
        _ime_control(ime_hwnd, IMC_GETOPENSTATUS, 0),
        _ime_control(ime_hwnd, IMC_GETCONVERSIONMODE, 0),
    )


def _resolve_ime_target(hwnd: int | None = None) -> int:
    return int(hwnd or _focused_target_hwnd() or 0)


def _ime_hwnd_for_target(target: int) -> int:
    if not target:
        return 0
    try:
        return int(ctypes.windll.imm32.ImmGetDefaultIMEWnd(int(target)) or 0)
    except Exception:
        return 0


def _target_thread_id(target: int) -> int:
    if not target:
        return 0
    try:
        pid = wintypes.DWORD(0)
        return int(ctypes.windll.user32.GetWindowThreadProcessId(int(target), ctypes.byref(pid)) or 0)
    except Exception:
        return 0


def _target_keyboard_layout(target: int) -> int:
    tid = _target_thread_id(target)
    if not tid:
        return 0
    try:
        return int(ctypes.windll.user32.GetKeyboardLayout(tid) or 0)
    except Exception:
        return 0


def _keyboard_layout_is_non_japanese(target: int) -> bool:
    """日本語以外だと確定できるときだけ True。取得不能なら False（スキップしない）。"""
    hkl = _target_keyboard_layout(target)
    lang_id = hkl & 0xFFFF
    if lang_id == 0:
        return False
    return (lang_id & 0x3FF) != LANG_JAPANESE


def _keyboard_layout_is_japanese(target: int) -> bool:
    hkl = _target_keyboard_layout(target)
    lang_id = hkl & 0xFFFF
    if lang_id == 0:
        return False
    return (lang_id & 0x3FF) == LANG_JAPANESE


def _find_japanese_hkl() -> int:
    user32 = ctypes.windll.user32
    try:
        count = int(user32.GetKeyboardLayoutList(0, None) or 0)
        if count > 0:
            arr = (ctypes.c_void_p * count)()
            got = int(user32.GetKeyboardLayoutList(count, arr) or 0)
            for i in range(max(0, got)):
                hkl = int(arr[i] or 0)
                if hkl and ((hkl & 0xFFFF) & 0x3FF) == LANG_JAPANESE:
                    return hkl
    except Exception:
        pass
    try:
        return int(user32.LoadKeyboardLayoutW("00000411", 1) or 0)
    except Exception:
        return 0


def _modifiers_released() -> bool:
    try:
        user32 = ctypes.windll.user32
        return all(not (user32.GetAsyncKeyState(vk) & 0x8000) for vk in _MODIFIER_VKS)
    except Exception:
        return True


def _wait_for_modifiers_released(timeout_sec: float = _MODIFIER_WAIT_SEC) -> bool:
    """Alt+Shift などの修飾が離されるまで待つ。残っているとローマ字がラテン文字になる。"""
    if _modifiers_released():
        return True
    deadline = time.monotonic() + max(0.0, float(timeout_sec))
    while time.monotonic() < deadline:
        time.sleep(0.02)
        if _modifiers_released():
            return True
    return _modifiers_released()


def _request_japanese_layout(target: int) -> bool:
    """対象スレッドが日本語配列になるまで WM_INPUTLANGCHANGEREQUEST を出す。"""
    if not target:
        return False
    if not _keyboard_layout_is_non_japanese(target):
        return True
    hkl = _find_japanese_hkl()
    if not hkl:
        return False
    user32 = ctypes.windll.user32
    try:
        user32.PostMessageW(int(target), WM_INPUTLANGCHANGEREQUEST, 0, int(hkl))
        fg = int(user32.GetForegroundWindow() or 0)
        if fg and fg != int(target):
            user32.PostMessageW(fg, WM_INPUTLANGCHANGEREQUEST, 0, int(hkl))
    except Exception:
        return False
    deadline = time.monotonic() + _LAYOUT_WAIT_SEC
    while time.monotonic() < deadline:
        if _keyboard_layout_is_japanese(target) or not _keyboard_layout_is_non_japanese(target):
            return not _keyboard_layout_is_non_japanese(target)
        time.sleep(_LAYOUT_POLL_SEC)
    return not _keyboard_layout_is_non_japanese(target)


def _ensure_japanese_layout(target: int) -> bool:
    if not _keyboard_layout_is_non_japanese(target):
        return True
    return _request_japanese_layout(target)


def _apply_ime_hiragana(target: int, ime_hwnd: int) -> None:
    imm32 = ctypes.windll.imm32
    himc = imm32.ImmGetContext(target)
    if himc:
        try:
            imm32.ImmSetOpenStatus(himc, 1)
            conv = wintypes.DWORD(0)
            sentence = wintypes.DWORD(0)
            if imm32.ImmGetConversionStatus(himc, ctypes.byref(conv), ctypes.byref(sentence)):
                mode = (
                    int(conv.value) | IME_CMODE_NATIVE | IME_CMODE_FULLSHAPE | IME_CMODE_ROMAN
                ) & ~IME_CMODE_KATAKANA
                imm32.ImmSetConversionStatus(himc, mode, int(sentence.value))
        finally:
            imm32.ImmReleaseContext(target, himc)

    _ime_control(ime_hwnd, IMC_SETOPENSTATUS, 1)
    mode_now = _ime_control(ime_hwnd, IMC_GETCONVERSIONMODE, 0)
    if mode_now is None:
        mode_now = 0
    new_mode = (
        int(mode_now) | IME_CMODE_NATIVE | IME_CMODE_FULLSHAPE | IME_CMODE_ROMAN
    ) & ~IME_CMODE_KATAKANA
    _ime_control(ime_hwnd, IMC_SETCONVERSIONMODE, new_mode)


def _ime_hiragana_status(target: int, ime_hwnd: int) -> tuple[bool, str]:
    if _keyboard_layout_is_non_japanese(target):
        return False, "ime_layout_not_japanese"
    if not ime_hwnd:
        return False, "ime_hwnd_missing"
    open_status, conv_mode = _read_ime_open_and_mode(target, ime_hwnd)
    if open_status is None or int(open_status) == 0:
        return False, "ime_open_unconfirmed"
    if conv_mode is None:
        return False, "ime_mode_unreadable"
    if (int(conv_mode) & IME_CMODE_NATIVE) == 0 or (int(conv_mode) & IME_CMODE_KATAKANA):
        return False, "ime_mode_not_hiragana"
    if (int(conv_mode) & IME_CMODE_ROMAN) == 0:
        return False, "ime_roman_missing"
    return True, "ime_hiragana_on"


def _capture_ime_lock(hwnd: int | None = None) -> dict[str, int] | None:
    target = _resolve_ime_target(hwnd)
    if not target:
        return None
    return {
        "hwnd": int(target),
        "tid": int(_target_thread_id(target) or 0),
        "hkl": int(_target_keyboard_layout(target) or 0),
        "pid": int(_window_pid(target) or 0),
    }


def _hwnd_matches_locked_target(hwnd: int, lock: dict[str, int]) -> bool:
    locked = int(lock.get("hwnd") or 0)
    if (not hwnd) or (not locked):
        return False
    if int(hwnd) == locked:
        return True
    if _window_root(hwnd) and _window_root(hwnd) == _window_root(locked):
        return True
    if _window_pid(hwnd) and _window_pid(hwnd) == int(lock.get("pid") or _window_pid(locked) or 0):
        return True
    return _is_ime_related_hwnd(hwnd)


def _ensure_locked_target_alive() -> bool:
    lock = _ime_lock
    if (not lock) or (not _ime_feed_active):
        return True
    locked = int(lock.get("hwnd") or 0)
    if not locked:
        return False
    current = _focused_target_hwnd()
    try:
        window_alive = bool(ctypes.windll.user32.IsWindow(locked))
    except Exception:
        window_alive = True
    # 単体テストの偽 HWND では IsWindow が偽になるので、フォーカス一致なら続行する。
    if (not window_alive) and int(current or 0) != locked:
        fg_now = 0
        try:
            fg_now = int(ctypes.windll.user32.GetForegroundWindow() or 0)
        except Exception:
            fg_now = 0
        if int(fg_now or 0) != locked and not _is_ime_related_hwnd(current) and not _is_ime_related_hwnd(fg_now):
            return False
    fg = 0
    try:
        fg = int(ctypes.windll.user32.GetForegroundWindow() or 0)
    except Exception:
        fg = 0
    # 候補 UI や TextInputHost にフォーカスが移っても、元の入力先が前面なら続行する。
    if _hwnd_matches_locked_target(current, lock) or _hwnd_matches_locked_target(fg, lock):
        if current and int(current) == locked:
            tid = _target_thread_id(current)
            if lock.get("tid") and tid and int(tid) != int(lock["tid"]):
                return False
        return True
    return False


def _confirm_ime_stable(hwnd: int | None = None) -> tuple[bool, str]:
    """同一対象で日本語・IME 開・ひらがな・ローマ字・修飾解放を連続確認する。"""
    last_reason = "ime_target_missing"
    matched = 0
    lock = _ime_lock or _capture_ime_lock(hwnd)
    polls = _STABLE_CONFIRM_POLLS if _ime_need_stable_confirm else 1
    for i in range(max(1, polls)):
        if lock and not _ensure_locked_target_alive():
            return False, "ime_target_changed"
        if not _modifiers_released():
            return False, "ime_modifiers_down"
        target = int((lock or {}).get("hwnd") or _resolve_ime_target(hwnd) or 0)
        if not target:
            return False, "ime_target_missing"
        if not _keyboard_layout_is_japanese(target) and _keyboard_layout_is_non_japanese(target):
            return False, "ime_layout_not_japanese"
        ime_hwnd = _ime_hwnd_for_target(target)
        ready, reason = _ime_hiragana_status(target, ime_hwnd)
        last_reason = reason
        if not ready:
            matched = 0
            if i + 1 < polls:
                time.sleep(_STABLE_CONFIRM_SEC)
        else:
            matched += 1
            if matched >= polls:
                return True, reason
    return False, last_reason


def _nudge_ime_on_with_convert() -> None:
    """SETOPENSTATUS が無視されたときの非トグル ON。修飾キー押下中は送らない。"""
    if not _modifiers_released():
        return
    _send_vk(VK_CONVERT)


def ensure_ime_hiragana_ready(hwnd: int | None = None) -> tuple[bool, str]:
    """ひらがな ON を確認できたときだけ True。未確認ならローマ字を送ってはいけない。"""
    retries = 0
    last_reason = "ime_target_missing"
    convert_sent = False
    try:
        if not _wait_for_modifiers_released():
            logger.warning("OS IME hiragana unconfirmed retries=%s reason=%s", retries, "ime_modifiers_down")
            return False, "ime_modifiers_down"

        target = _resolve_ime_target(hwnd)
        if not target:
            logger.warning("OS IME hiragana unconfirmed retries=%s reason=%s", retries, last_reason)
            return False, last_reason
        global _ime_lock
        _ime_lock = _capture_ime_lock(target)

        if not _ensure_japanese_layout(target):
            last_reason = "ime_layout_not_japanese"

        ime_hwnd = _ime_hwnd_for_target(target)
        ready, reason = _ime_hiragana_status(target, ime_hwnd)
        if (not ready) and reason == "ime_roman_missing" and ime_hwnd:
            _apply_ime_hiragana(target, ime_hwnd)
            ready, reason = _ime_hiragana_status(target, ime_hwnd)
        if ready:
            stable, stable_reason = _confirm_ime_stable(target)
            if stable:
                return True, stable_reason
            last_reason = stable_reason
            ready = False
        last_reason = reason if ready is False and last_reason == "ime_hiragana_on" else last_reason
        if not ready:
            last_reason = last_reason or reason

        for wait_sec in _IME_RETRY_WAITS_SEC:
            retries += 1
            if not _wait_for_modifiers_released(0.2):
                last_reason = "ime_modifiers_down"
                time.sleep(wait_sec)
                continue
            target = _resolve_ime_target(hwnd)
            if not target:
                last_reason = "ime_target_missing"
                time.sleep(wait_sec)
                continue
            if not _ensure_japanese_layout(target):
                last_reason = "ime_layout_not_japanese"
                time.sleep(wait_sec)
                continue
            ime_hwnd = _ime_hwnd_for_target(target)
            if ime_hwnd:
                _apply_ime_hiragana(target, ime_hwnd)
            time.sleep(wait_sec)
            target = _resolve_ime_target(hwnd) or target
            ime_hwnd = _ime_hwnd_for_target(target)
            ready, reason = _ime_hiragana_status(target, ime_hwnd)
            if ready:
                stable, stable_reason = _confirm_ime_stable(target)
                if stable:
                    logger.info("OS IME hiragana ready retries=%s", retries)
                    return True, stable_reason
                reason = stable_reason
            if (not convert_sent) and reason == "ime_open_unconfirmed":
                _nudge_ime_on_with_convert()
                convert_sent = True
                if ime_hwnd:
                    _apply_ime_hiragana(target, ime_hwnd)
                time.sleep(0.05)
                target = _resolve_ime_target(hwnd) or target
                ime_hwnd = _ime_hwnd_for_target(target)
                ready, reason = _ime_hiragana_status(target, ime_hwnd)
                if ready:
                    stable, stable_reason = _confirm_ime_stable(target)
                    if stable:
                        logger.info("OS IME hiragana ready retries=%s convert=1", retries)
                        return True, stable_reason
                    reason = stable_reason
            last_reason = reason

        if _keyboard_layout_is_non_japanese(target):
            last_reason = "ime_layout_not_japanese"
        logger.warning(
            "OS IME hiragana unconfirmed retries=%s reason=%s",
            retries,
            last_reason,
        )
        return False, last_reason
    except Exception as e:
        logger.debug("enable IME failed: %s", e)
        logger.warning("OS IME hiragana unconfirmed retries=%s reason=%s", retries, "ime_api_failed")
        return False, "ime_api_failed"


def enable_ime_hiragana(hwnd: int | None = None) -> bool:
    ok, _reason = ensure_ime_hiragana_ready(hwnd)
    return ok


def _output_language_allows_os_ime() -> bool:
    """OS 標準 IME 変換は日本語出力のときだけ使う。"""
    try:
        from core.settings import settings_manager

        lang = (settings_manager.get_language_code() or "ja").strip().lower()
    except Exception:
        lang = "ja"
    return lang == "ja" or lang.startswith("ja-")


def _text_allows_os_ime(text: str) -> bool:
    src = text or ""
    if "@" in src or "＠" in src:
        return False
    if not _KANA_RE.search(src) and not _KANJI_RE.search(src):
        return False
    return _output_language_allows_os_ime()


_MIXED_LATIN_RE = re.compile(r"[A-Za-z]")
_MIXED_JP_RE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
_MIXED_TOKEN_RE = re.compile(
    r"[A-Za-z][A-Za-z0-9]*"
    r"|[0-9]+"
    r"|[ \t]+"
    r"|[\u3040-\u30ff\u4e00-\u9fffー々〆ヵヶ、。！？!?.,\-]+"
    r"|."
)


def has_latin_japanese_mix(text: str) -> bool:
    src = unicodedata.normalize("NFKC", text or "")
    if not _MIXED_JP_RE.search(src):
        return False
    if _MIXED_LATIN_RE.search(src):
        return True
    return bool(_ASCII_VERSION_SPAN_RE.search(src))


def split_latin_japanese_segment_spans(
    text: str,
) -> list[tuple[str, str, int, int]] | None:
    """混在文を (kind, text, start, end) に分ける。数字+単位は 1 つの ascii 単位。"""
    src = unicodedata.normalize("NFKC", text or "")
    if not src or "\n" in src or "\r" in src or "\t" in src:
        return None
    from core.spoken_literals import find_ascii_filename_spans

    file_spans = _ascii_uncommitted_spans(src, find_ascii_filename_spans(src))
    raw: list[tuple[str, str, int, int]] = []

    def _append_token(kind: str, tok: str, start: int, end: int) -> None:
        if raw and raw[-1][0] == kind and kind in ("jp", "latin"):
            prev = raw[-1]
            raw[-1] = (kind, prev[1] + tok, prev[2], end)
        else:
            raw.append((kind, tok, start, end))

    def _tokenize_range(start: int, end: int) -> bool:
        chunk = src[start:end]
        for m in _MIXED_TOKEN_RE.finditer(chunk):
            tok = m.group(0)
            abs_start = start + m.start()
            abs_end = start + m.end()
            if tok.isspace():
                kind = "space"
            elif _MIXED_LATIN_RE.search(tok) and re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", tok):
                kind = "latin"
            elif tok.isdigit():
                kind = "digit"
            elif _MIXED_JP_RE.search(tok) or all(
                ch in "ー々〆ヵヶ、。！？!?.,-" for ch in tok
            ):
                kind = "jp"
            else:
                return False
            _append_token(kind, tok, abs_start, abs_end)
        return True

    pos = 0
    for file_start, file_end in file_spans:
        if file_start < pos:
            continue
        if file_start > pos and not _tokenize_range(pos, file_start):
            return None
        raw.append(("ascii", src[file_start:file_end], file_start, file_end))
        pos = file_end
    if pos < len(src) and not _tokenize_range(pos, len(src)):
        return None
    merged: list[tuple[str, str, int, int]] = []
    for kind, tok, start, end in raw:
        if (
            merged
            and kind in ("digit", "latin")
            and merged[-1][0] in ("digit", "latin", "ascii")
        ):
            prev = merged[-1]
            merged[-1] = ("ascii", prev[1] + tok, prev[2], end)
        else:
            merged.append((kind, tok, start, end))
    return merged


def split_latin_japanese_segments(text: str) -> list[tuple[str, str]] | None:
    """日本語＋英字混在を (kind, text) に分ける。扱えない文字があれば None。"""
    spans = split_latin_japanese_segment_spans(text)
    if not spans:
        return None
    return [(kind, tok) for kind, tok, _s, _e in spans]


def prepare_mixed_ime_segments(text: str) -> list[tuple[str, str]] | None:
    """混在文を挿入単位へ。日本語区間はローマ字、英数字は貼り付け用原文。失敗時 None。"""
    src = unicodedata.normalize("NFKC", text or "")
    spans = split_latin_japanese_segment_spans(src)
    if not spans:
        return None
    prepared: list[tuple[str, str]] = []
    for kind, tok, start, end in spans:
        if kind == "jp":
            hira = to_hiragana(
                tok,
                context=src,
                span_start=start,
                span_len=end - start,
            )
            if not hira:
                roma = prepare_ime_romaji(tok)
            else:
                hira_n = _normalize_ime_source(hira)
                roma = hira_to_romaji(hira_n)
                if roma and len(hira_n) > _IME_MAX_COMPOSITION_CHARS:
                    roma = None
            if not roma:
                return None
            prepared.append(("ime", roma))
            continue
        if kind in ("latin", "digit", "space", "ascii"):
            prepared.append(("paste", tok if kind != "space" else " "))
            continue
        return None
    if not any(kind == "ime" for kind, _ in prepared):
        return None
    return prepared


def _paste_committed_text(text: str) -> bool:
    if not text:
        return True
    if not _ensure_locked_target_alive():
        _mark_target_changed()
        return False
    try:
        from core.injector import inject_text

        inject_text(text)
        _ime_diag("clipboard_paste", span=text, ok=True)
        return True
    except Exception as e:
        logger.warning("mixed IME committed paste failed: %s", e)
        _ime_diag("clipboard_fail", span=text, error=str(e))
        return False


_UNCOMMITTED_FILENAME_RE = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9_-]*(?:\.[A-Za-z0-9][A-Za-z0-9_-]*)*\.[A-Za-z][A-Za-z0-9]*"
)
_UNCOMMITTED_VERSION_RE = re.compile(
    r"(?:[A-Za-z][A-Za-z0-9_-]*)?\d+(?:\.\d+)+"
)
_ASCII_VERSION_SPAN_RE = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"(?:[A-Za-z][A-Za-z0-9_-]*)?\d+(?:\.\d+)+"
    r"(?![A-Za-z0-9_])"
)


def _is_uncommitted_filename_token(token: str) -> bool:
    if not token:
        return False
    return bool(
        _UNCOMMITTED_FILENAME_RE.fullmatch(token)
        or _UNCOMMITTED_VERSION_RE.fullmatch(token)
    )


def _ascii_uncommitted_spans(
    src: str,
    file_spans: list[tuple[int, int]],
) -> list[tuple[int, int]]:
    spans = list(file_spans)
    occupied = list(file_spans)
    for m in _ASCII_VERSION_SPAN_RE.finditer(src or ""):
        if any(start < m.end() and m.start() < end for start, end in occupied):
            continue
        spans.append((m.start(), m.end()))
        occupied.append((m.start(), m.end()))
    spans.sort()
    return spans


def mixed_latin_can_stay_uncommitted(text: str) -> bool:
    """先頭大文字の英単語、または小文字ファイル名なら未確定のまま混ぜられる。"""
    segs = split_latin_japanese_segments(text)
    if not segs:
        return False
    saw_latin = False
    prev_kind = ""
    for idx, (kind, tok) in enumerate(segs):
        if kind == "latin":
            if (not tok.isalpha()) or (not tok[0].isupper()):
                return False
            saw_latin = True
            prev_kind = kind
            continue
        if kind == "ascii" and _is_uncommitted_filename_token(tok):
            saw_latin = True
            prev_kind = kind
            continue
        if kind == "space":
            next_kind = segs[idx + 1][0] if idx + 1 < len(segs) else ""
            if prev_kind != "latin" or next_kind != "latin" or tok != " " * len(tok):
                return False
            prev_kind = kind
            continue
        if kind != "jp":
            return False
        prev_kind = kind
    return saw_latin


def _wait_prefix_ime_committed() -> bool:
    """前半 IME の確定完了と対象同一性を確認してから次区間へ進む。"""
    if not _ensure_locked_target_alive():
        _mark_target_changed()
        return False
    snap = _ime_progress_snapshot()
    _ime_diag("ime_settle", comp_len=len(snap[1] or ""), text_len=snap[0])
    if snap[1]:
        _wait_for_ime_settle(0.8)
        snap = _ime_progress_snapshot()
        if snap[1]:
            return False
    return _ensure_locked_target_alive()


def _restore_hiragana_after_latin() -> bool:
    """Shift+英字で英数モードへ落ちた IME を、未確定のままひらがなへ戻す。"""
    global _ime_need_stable_confirm
    if not _ensure_locked_target_alive():
        return False
    target = int((_ime_lock or {}).get("hwnd") or _resolve_ime_target() or 0)
    if not target:
        return False
    _ime_need_stable_confirm = True
    ime_hwnd = _ime_hwnd_for_target(target)
    if ime_hwnd:
        _apply_ime_hiragana(target, ime_hwnd)
    ready, _reason = ensure_ime_hiragana_ready(target)
    return ready


def _cancel_ime_composition() -> None:
    try:
        _send_vk(VK_ESCAPE)
    except Exception as e:
        logger.debug("IME composition cancel failed: %s", e)


def _send_latin_letters_uncommitted(token: str) -> bool:
    """大文字は Shift+英字、小文字はそのまま送る。ひらがな復帰は呼び出し側で行う。"""
    if not token or (not token.isalpha()) or (not token[0].isupper()):
        return False
    try:
        for ch in token:
            if "A" <= ch <= "Z":
                _send_shifted_vk(ord(ch))
            elif "a" <= ch <= "z":
                _send_vk(ord(ch.upper()))
            else:
                return False
        time.sleep(0.04)
        return True
    except Exception as e:
        logger.warning("uncommitted latin send failed: %s", e)
        return False


def _send_latin_uncommitted(token: str) -> bool:
    """大文字は Shift+英字、小文字はそのまま送り、最後にひらがなへ戻す。"""
    if not _send_latin_letters_uncommitted(token):
        return False
    return _restore_hiragana_after_latin()


def _caps_lock_on() -> bool:
    try:
        return bool(ctypes.windll.user32.GetKeyState(0x14) & 1)
    except Exception:
        return False


def _set_ime_alnum_keep_open() -> bool:
    """未確定を保ったまま半角英数モードへ切り替える。IME は開いたままにする。"""
    target = int((_ime_lock or {}).get("hwnd") or _resolve_ime_target() or 0)
    if not target:
        return False
    imm32 = ctypes.windll.imm32
    himc = imm32.ImmGetContext(target)
    ok = False
    if himc:
        try:
            conv = wintypes.DWORD(0)
            sentence = wintypes.DWORD(0)
            if imm32.ImmGetConversionStatus(himc, ctypes.byref(conv), ctypes.byref(sentence)):
                mode = (int(conv.value) | IME_CMODE_ROMAN) & ~(
                    IME_CMODE_NATIVE | IME_CMODE_KATAKANA | IME_CMODE_FULLSHAPE
                )
                ok = bool(imm32.ImmSetConversionStatus(himc, mode, int(sentence.value)))
            imm32.ImmSetOpenStatus(himc, 1)
        finally:
            imm32.ImmReleaseContext(target, himc)
    ime_hwnd = _ime_hwnd_for_target(target)
    if ime_hwnd:
        mode_now = _ime_control(ime_hwnd, IMC_GETCONVERSIONMODE, 0) or 0
        new_mode = (int(mode_now) | IME_CMODE_ROMAN) & ~(
            IME_CMODE_NATIVE | IME_CMODE_KATAKANA | IME_CMODE_FULLSHAPE
        )
        _ime_control(ime_hwnd, IMC_SETCONVERSIONMODE, new_mode)
        _ime_control(ime_hwnd, IMC_SETOPENSTATUS, 1)
        ok = True
    time.sleep(0.06)
    return ok


def _send_filename_uncommitted(token: str) -> bool:
    """半角英数モードで小文字と無修飾ピリオドを未確定のまま送る。"""
    if not _is_uncommitted_filename_token(token) or _caps_lock_on():
        return False
    try:
        for ch in token:
            if ch == ".":
                _send_vk(VK_OEM_PERIOD)
            elif "A" <= ch <= "Z":
                _send_shifted_vk(ord(ch))
            elif "a" <= ch <= "z":
                _send_vk(ord(ch.upper()))
            elif "0" <= ch <= "9":
                _send_vk(ord(ch))
            elif ch == "-":
                _send_vk(VK_OEM_MINUS)
            elif ch == "_":
                return False
            else:
                return False
        time.sleep(0.04)
        return True
    except Exception as e:
        logger.warning("uncommitted filename send failed: %s", e)
        return False


def _start_filename_composition_seed() -> bool:
    """先頭がファイル名のとき、未確定を開始する仮の「ｋ」を置く。"""
    try:
        _send_vk(ord("K"))
        time.sleep(0.06)
        return True
    except Exception as e:
        logger.warning("filename composition seed failed: %s", e)
        return False


def _remove_filename_composition_seed() -> bool:
    """仮の先頭「ｋ」を消し、続きを文末へ足せる位置へ戻す。"""
    try:
        _send_vk(0x24)  # Home
        time.sleep(0.04)
        _send_vk(0x2E)  # Delete
        time.sleep(0.04)
        _send_vk(0x23)  # End
        time.sleep(0.04)
        return True
    except Exception as e:
        logger.warning("filename composition seed removal failed: %s", e)
        return False


def _send_alnum_halfwidth_space() -> bool:
    """英数サブモード中の Space は変換せず半角スペースを未確定のまま入れる。"""
    try:
        _send_vk(VK_SPACE)
        time.sleep(0.04)
        return True
    except Exception as e:
        logger.warning("uncommitted halfwidth space send failed: %s", e)
        return False


def try_feed_os_ime_mixed_uncommitted(text: str) -> bool:
    """英字と日本語を 1 本の未確定文字列にし、Space を 1 回だけ送る。"""
    if not mixed_latin_can_stay_uncommitted(text):
        return False
    segs = split_latin_japanese_segments(text)
    if not segs:
        return False
    planned: list[tuple[str, str]] = []
    composition_chars = 0
    for kind, tok in segs:
        if kind == "jp":
            roma = prepare_ime_romaji(tok)
            if not roma:
                return False
            hira = to_hiragana(_normalize_ime_source(tok))
            composition_chars += len(hira or tok)
            planned.append(("jp", roma))
            continue
        if kind == "latin":
            composition_chars += len(tok)
            planned.append(("latin", tok))
            continue
        if kind == "ascii" and _is_uncommitted_filename_token(tok):
            composition_chars += len(tok)
            planned.append(("filename", tok))
            continue
        if kind == "space":
            composition_chars += len(tok)
            planned.append(("space", tok))
            continue
        return False
    if composition_chars > _IME_MAX_COMPOSITION_CHARS:
        logger.warning("OS IME paste fallback reason=%s", "ime_composition_too_long")
        return False
    if not planned or not any(kind == "jp" for kind, _ in planned):
        return False
    if any(kind == "filename" for kind, _ in planned) and _caps_lock_on():
        logger.warning("OS IME paste fallback reason=%s", "ime_capslock_on")
        return False

    if not _wait_for_modifiers_released():
        logger.warning("OS IME paste fallback reason=%s", "ime_modifiers_down")
        return False
    ready, reason = ensure_ime_hiragana_ready()
    if not ready:
        logger.warning("OS IME paste fallback reason=%s", reason)
        return False
    target = _resolve_ime_target()
    if _keyboard_layout_is_non_japanese(target):
        logger.warning("OS IME paste fallback reason=%s", "ime_layout_not_japanese")
        return False
    if not _modifiers_released():
        logger.warning("OS IME paste fallback reason=%s", "ime_modifiers_down")
        return False

    started = False
    in_alnum = False
    seed_pending = bool(planned and planned[0][0] == "filename")

    def _fail_after_start() -> bool:
        if started:
            _set_ime_send_status(IME_SEND_PARTIAL)
            _cancel_ime_composition()
        return False

    try:
        if seed_pending:
            started = True
            if not _start_filename_composition_seed():
                return _fail_after_start()
        for kind, payload in planned:
            started = True
            if kind == "jp":
                if in_alnum and not _restore_hiragana_after_latin():
                    logger.warning("OS IME uncommitted restore before japanese failed")
                    return _fail_after_start()
                in_alnum = False
                ready, reason = ensure_ime_hiragana_ready()
                if (not ready) or (not send_romaji_keys(payload)):
                    logger.warning(
                        "OS IME uncommitted japanese failed reason=%s",
                        reason if not ready else "ime_romaji_send_failed",
                    )
                    return _fail_after_start()
            elif kind == "latin":
                if not _send_latin_letters_uncommitted(payload):
                    logger.warning("OS IME uncommitted latin failed")
                    return _fail_after_start()
                in_alnum = True
            elif kind == "filename":
                if not _set_ime_alnum_keep_open():
                    logger.warning("OS IME uncommitted filename mode failed")
                    return _fail_after_start()
                if not _send_filename_uncommitted(payload):
                    logger.warning("OS IME uncommitted filename failed")
                    return _fail_after_start()
                if seed_pending:
                    if not _remove_filename_composition_seed():
                        logger.warning("OS IME uncommitted filename seed removal failed")
                        return _fail_after_start()
                    seed_pending = False
                in_alnum = True
            elif kind == "space":
                if (not in_alnum) or (not _send_alnum_halfwidth_space()):
                    logger.warning("OS IME uncommitted space failed")
                    return _fail_after_start()
            else:
                return _fail_after_start()
        if in_alnum and not _restore_hiragana_after_latin():
            logger.warning("OS IME uncommitted restore before convert failed")
            return _fail_after_start()
        time.sleep(_SPACE_WAIT_SEC)
        _send_vk(VK_SPACE)
        _wait_for_ime_settle()
        _set_ime_send_status(IME_SEND_CONFIRMED)
        return True
    except Exception as e:
        logger.warning("OS IME uncommitted mixed failed: %s", e)
        return _fail_after_start()


def try_feed_os_ime_mixed(text: str) -> bool:
    """先頭大文字の英字や小文字ファイル名は未確定のまま 1 回変換する。それ以外は英字を貼り付ける。"""
    if mixed_latin_can_stay_uncommitted(text):
        if try_feed_os_ime_mixed_uncommitted(text):
            return True
        if ime_send_status() != IME_SEND_UNSENT:
            return False
    prepared = prepare_mixed_ime_segments(text)
    if not prepared:
        logger.warning("OS IME paste fallback reason=%s", "ime_mixed_unprepared")
        return False
    if not _wait_for_modifiers_released():
        logger.warning("OS IME paste fallback reason=%s", "ime_modifiers_down")
        return False
    ready, reason = ensure_ime_hiragana_ready()
    if not ready:
        logger.warning("OS IME paste fallback reason=%s", reason)
        return False
    target = _resolve_ime_target()
    if _keyboard_layout_is_non_japanese(target):
        logger.warning("OS IME paste fallback reason=%s", "ime_layout_not_japanese")
        return False
    if not _modifiers_released():
        logger.warning("OS IME paste fallback reason=%s", "ime_modifiers_down")
        return False

    inserted = False
    confirmed_until = 0
    for idx, (kind, payload) in enumerate(prepared):
        if not _ensure_locked_target_alive():
            _mark_target_changed()
            _set_ime_send_status(IME_SEND_PARTIAL if inserted else IME_SEND_UNSENT)
            return False
        if kind == "paste":
            if inserted and not _wait_prefix_ime_committed():
                _ime_diag("fail", reason="prefix_ime_unsettled")
                _set_ime_send_status(IME_SEND_PARTIAL)
                return False
            if not _paste_committed_text(payload):
                _ime_diag("fail", reason="clipboard_or_paste")
                if not inserted:
                    _set_ime_send_status(IME_SEND_UNSENT)
                    return False
                _set_ime_send_status(IME_SEND_PARTIAL)
                return False
            inserted = True
            confirmed_until = idx + 1
            _set_ime_send_status(IME_SEND_PARTIAL)
            time.sleep(0.08)
            continue
        if inserted and not _wait_prefix_ime_committed():
            _ime_diag("fail", reason="prefix_ime_unsettled_before_jp")
            _set_ime_send_status(IME_SEND_PARTIAL)
            return False
        ready, reason = ensure_ime_hiragana_ready()
        if (not ready) or (not send_romaji_then_space(payload)):
            logger.warning(
                "OS IME mixed japanese failed reason=%s inserted=%s",
                reason if not ready else "ime_romaji_send_failed",
                inserted,
            )
            _ime_diag("fail", reason=reason if not ready else "ime_romaji_send_failed")
            if not inserted and ime_send_status() == IME_SEND_UNSENT:
                return False
            # 確認済み区間は再送しない。不明なら残りも自動貼り付けしない。
            if inserted and ime_send_status() != IME_SEND_PARTIAL:
                rest_src = _mixed_remaining_source(text, prepared, idx)
                if rest_src and _paste_committed_text(rest_src):
                    _set_ime_send_status(IME_SEND_CONFIRMED)
                    return True
            _set_ime_send_status(IME_SEND_PARTIAL)
            return False
        inserted = True
        confirmed_until = idx + 1
        _set_ime_send_status(IME_SEND_PARTIAL)
    _ = confirmed_until
    _set_ime_send_status(IME_SEND_CONFIRMED)
    return True


def _mixed_remaining_source(
    original: str,
    prepared: list[tuple[str, str]],
    failed_idx: int,
) -> str:
    """失敗箇所以降に対応する原文断片。復元できないときは残り全体を返す。"""
    src = unicodedata.normalize("NFKC", original or "")
    spans = split_latin_japanese_segment_spans(src) or []
    if failed_idx <= 0:
        return src
    if 0 <= failed_idx < len(spans):
        return src[spans[failed_idx][2] :]
    if failed_idx >= len(spans) and spans:
        return ""
    return "".join(p for _k, p in prepared[failed_idx:])


def try_feed_os_ime(text: str) -> bool:
    """成功したら True。失敗時は何も確定入力せず False（呼び出し側で貼り付け）。

    全文を 1 回の未確定文字列として送り、Space を 1 回だけ送る。Enter は送らない。
    先頭大文字の英字や小文字ファイル名は未確定のまま 1 回変換する。それ以外の英字混在は英字を貼り付ける。
    """
    src = text or ""
    global _ime_lock, _ime_need_stable_confirm, _ime_feed_active
    _ime_lock = None
    _ime_feed_active = True
    _set_ime_send_status(IME_SEND_UNSENT)
    if not src.strip():
        _ime_feed_active = False
        return False
    if not _text_allows_os_ime(src):
        logger.warning("OS IME paste fallback reason=%s", "ime_language_not_japanese")
        _ime_feed_active = False
        return False
    if len(src) > _IME_MAX_SOURCE_CHARS:
        logger.warning("OS IME paste fallback reason=%s", "ime_source_too_long")
        _ime_feed_active = False
        return False
    _ime_diag("feed_begin", text=src, mixed=has_latin_japanese_mix(src))
    if has_latin_japanese_mix(src):
        ok = try_feed_os_ime_mixed(src)
        if ok:
            _ime_need_stable_confirm = False
            _set_ime_send_status(IME_SEND_CONFIRMED)
        _ime_feed_active = False
        return ok
    roma = prepare_ime_romaji(src)
    if not roma:
        logger.warning("OS IME paste fallback reason=%s", "ime_composition_unprepared")
        _ime_diag("fail", reason="ime_composition_unprepared", romaji="")
        _ime_feed_active = False
        return False
    _ime_diag("romaji_ready", romaji=roma)

    if not _wait_for_modifiers_released():
        logger.warning("OS IME paste fallback reason=%s", "ime_modifiers_down")
        _ime_feed_active = False
        return False
    ready, reason = ensure_ime_hiragana_ready()
    if not ready:
        logger.warning("OS IME paste fallback reason=%s", reason)
        _ime_feed_active = False
        return False
    target = _resolve_ime_target()
    if _keyboard_layout_is_non_japanese(target):
        logger.warning("OS IME paste fallback reason=%s", "ime_layout_not_japanese")
        _ime_feed_active = False
        return False
    if not _modifiers_released():
        logger.warning("OS IME paste fallback reason=%s", "ime_modifiers_down")
        _ime_feed_active = False
        return False
    if not _ensure_locked_target_alive():
        _mark_target_changed()
        _ime_feed_active = False
        return False

    if not send_romaji_then_space(roma):
        logger.warning("OS IME romaji send failed; fallback to paste")
        _ime_diag("fail", reason="ime_romaji_send_failed")
        if ime_send_status() == IME_SEND_UNSENT:
            _ime_feed_active = False
            return False
        _set_ime_send_status(IME_SEND_PARTIAL)
        _ime_feed_active = False
        return False
    _set_ime_send_status(IME_SEND_CONFIRMED)
    _ime_need_stable_confirm = False
    _ime_feed_active = False
    return True


def inject_normal_text(text: str) -> bool:
    """通常入力。IME で送れたら True。フォールバック時は辞書を適用して Ctrl+V し False。

    単独発話のスラッシュ正規化だけは辞書より先に行い、IME も辞書も通さない。
    """
    from core.injector import inject_text

    t = text or ""
    if not t:
        return False
    begin_ime_diag_session()
    try:
        from core.dictionary import spoken_slash_symbol

        slash = spoken_slash_symbol(t)
        if slash is not None:
            inject_text(slash)
            return True
    except Exception as e:
        logger.debug("slash symbol normalize: %s", e)
    try:
        from core.spoken_literals import (
            needs_literal_paste,
            repair_spoken_literals,
            spoken_at_symbol,
        )

        repaired = repair_spoken_literals(t)
        alone_at = spoken_at_symbol(repaired)
        if alone_at is not None:
            inject_text(alone_at)
            return True
        if needs_literal_paste(repaired):
            pasted = repaired
            try:
                from core.dictionary import dictionary_manager

                pasted = dictionary_manager.apply(repaired) or repaired
            except Exception as e:
                logger.debug("literal paste dictionary: %s", e)
            inject_text(pasted)
            return False
        t = repaired
    except Exception as e:
        logger.debug("literal normalize: %s", e)
    try:
        if _text_allows_os_ime(t) and try_feed_os_ime(t):
            return True
    except Exception as e:
        logger.warning("OS IME feed error: %s", e)
        _set_ime_send_status(IME_SEND_PARTIAL)
    if ime_send_status() == IME_SEND_PARTIAL or _ime_skip_fallback_paste:
        logger.warning("OS IME partial send; skip full paste fallback")
        _ime_diag("partial", reason="skip_full_paste")
        return False
    if _ime_lock and not _ensure_locked_target_alive():
        logger.warning("OS IME target changed; skip paste to new focus")
        _mark_target_changed()
        return False
    pasted = t
    try:
        from core.dictionary import dictionary_manager

        pasted = dictionary_manager.apply(t) or t
    except Exception as e:
        logger.debug("dictionary fallback apply: %s", e)
        pasted = t
    inject_text(pasted)
    return False
