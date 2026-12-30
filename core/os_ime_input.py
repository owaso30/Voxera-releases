"""認識結果をひらがな化し、OS 標準 IME へローマ字キーで流し込む。

KEYEVENTF_UNICODE は IME を迂回するため使わない。失敗時は呼び出し側が Ctrl+V へ戻す。
"""
from __future__ import annotations

import ctypes
import logging
import re
import time
import unicodedata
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

_IFE_CLSID = "{46b73c9c-0e62-41ee-86c0-2f8997777f48}"
_IFE_IID = "{019F7153-E6DB-11D0-83C3-00C04FDDB82E}"
_ife_probe: dict[str, Any] | None = None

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
    """IFELanguage の生成可否と GetPhonetic 可否を一度だけ実測する。"""
    global _ife_probe
    if _ife_probe is not None:
        return dict(_ife_probe)
    result: dict[str, Any] = {
        "created": False,
        "get_phonetic": False,
        "error": "",
        "sample": "",
        "elapsed_ms": 0.0,
    }
    t0 = time.perf_counter()
    try:
        import pythoncom
        import pywintypes

        pythoncom.CoInitialize()
        clsid = pywintypes.IID(_IFE_CLSID)
        unk = pythoncom.CoCreateInstance(
            clsid,
            None,
            pythoncom.CLSCTX_INPROC_SERVER,
            pythoncom.IID_IUnknown,
        )
        result["created"] = unk is not None
        try:
            iid = pywintypes.IID(_IFE_IID)
            unk.QueryInterface(iid)
            result["get_phonetic"] = True
        except Exception as e:
            result["error"] = f"QueryInterface IFELanguage failed: {e}"
    except Exception as e:
        result["error"] = str(e)
    result["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    _ife_probe = result
    logger.info(
        "ifelanguage probe created=%s phonetic=%s ms=%s err=%s",
        result["created"],
        result["get_phonetic"],
        result["elapsed_ms"],
        result["error"],
    )
    return dict(result)


_IKU_KEEP_BEFORE_RE = re.compile(r"(?:に|へ|まで|から|て)$")


def _rewrite_ime_reading_surface(src: str) -> str:
    """pykakasi が文脈を見ずに誤読する表記を、IME 用の読みへ寄せる。"""
    text = src or ""
    if not text:
        return ""
    # 漢字の「今日は」「今晚は」は日付・夜の意味。挨拶のかな表記は触らない。
    text = text.replace("今日は", "きょうは").replace("今晚は", "こんばんは")
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text.startswith("行っ", i):
            before = text[:i]
            prev = text[i - 1] if i else ""
            prev_kanji = bool(prev and _KANJI_RE.match(prev))
            keep_iku = bool(_IKU_KEEP_BEFORE_RE.search(before))
            if (not prev_kanji) and (not keep_iku):
                out.append("おこなっ")
                i += 2
                continue
        out.append(text[i])
        i += 1
    return "".join(out)


def to_hiragana(text: str) -> str:
    """漢字かな交じりをひらがなへ。失敗時は空文字。"""
    src = unicodedata.normalize("NFKC", text or "")
    if not src:
        return ""
    src = _rewrite_ime_reading_surface(src)
    probe_ifelanguage()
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
    if _KANJI_RE.search(converted):
        return ""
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


def _ime_progress_snapshot() -> tuple[int, str]:
    """確定文字数と未確定文字列。取得できない項目は空で返す。"""
    target = _focused_target_hwnd()
    if not target:
        return 0, ""
    text_len = 0
    try:
        text_len = int(ctypes.windll.user32.SendMessageW(int(target), 0x000E, 0, 0) or 0)
    except Exception:
        text_len = 0
    comp = ""
    try:
        imm32 = ctypes.windll.imm32
        himc = imm32.ImmGetContext(int(target))
        if himc:
            try:
                nbytes = int(imm32.ImmGetCompositionStringW(himc, 8, None, 0) or 0)
                if nbytes > 0:
                    buf = ctypes.create_unicode_buffer(nbytes // 2 + 2)
                    imm32.ImmGetCompositionStringW(himc, 8, buf, nbytes)
                    comp = buf.value
            finally:
                imm32.ImmReleaseContext(int(target), himc)
    except Exception:
        comp = ""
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


def send_romaji_keys(romaji: str) -> bool:
    """ローマ字キーだけ送り、Space 変換はしない。"""
    if not romaji or not _ROMAJI_OK_RE.match(romaji):
        return False
    try:
        for ch in romaji:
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
        return True
    except Exception as e:
        logger.warning("romaji key send failed: %s", e)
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
    return True, "ime_hiragana_on"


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

        if not _ensure_japanese_layout(target):
            last_reason = "ime_layout_not_japanese"

        ime_hwnd = _ime_hwnd_for_target(target)
        ready, reason = _ime_hiragana_status(target, ime_hwnd)
        if ready:
            if ime_hwnd:
                mode_now = _ime_control(ime_hwnd, IMC_GETCONVERSIONMODE, 0)
                if mode_now is not None and (int(mode_now) & IME_CMODE_ROMAN) == 0:
                    _apply_ime_hiragana(target, ime_hwnd)
                    ready, reason = _ime_hiragana_status(target, ime_hwnd)
                    if not ready:
                        last_reason = reason
                    else:
                        return True, reason
                else:
                    return True, reason
            else:
                return True, reason
        last_reason = reason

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
                logger.info("OS IME hiragana ready retries=%s", retries)
                return True, reason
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
                    logger.info("OS IME hiragana ready retries=%s convert=1", retries)
                    return True, reason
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
    return bool(_MIXED_LATIN_RE.search(src) and _MIXED_JP_RE.search(src))


def split_latin_japanese_segments(text: str) -> list[tuple[str, str]] | None:
    """日本語＋英字混在を (kind, text) に分ける。扱えない文字があれば None。"""
    src = unicodedata.normalize("NFKC", text or "")
    if not src or "\n" in src or "\r" in src or "\t" in src:
        return None
    out: list[tuple[str, str]] = []
    for m in _MIXED_TOKEN_RE.finditer(src):
        tok = m.group(0)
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
            return None
        if out and out[-1][0] == kind and kind in ("jp", "latin"):
            out[-1] = (kind, out[-1][1] + tok)
        else:
            out.append((kind, tok))
    return out


def prepare_mixed_ime_segments(text: str) -> list[tuple[str, str]] | None:
    """混在文を挿入単位へ。日本語区間はローマ字、英字は貼り付け用原文。失敗時 None。"""
    segs = split_latin_japanese_segments(text)
    if not segs:
        return None
    prepared: list[tuple[str, str]] = []
    for kind, tok in segs:
        if kind == "jp":
            roma = prepare_ime_romaji(tok)
            if not roma:
                return None
            prepared.append(("ime", roma))
            continue
        if kind in ("latin", "digit", "space"):
            prepared.append(("paste", tok if kind != "space" else " "))
            continue
        return None
    if not any(kind == "ime" for kind, _ in prepared):
        return None
    return prepared


def _paste_committed_text(text: str) -> bool:
    if not text:
        return True
    try:
        from core.injector import inject_text

        inject_text(text)
        return True
    except Exception as e:
        logger.warning("mixed IME committed paste failed: %s", e)
        return False


def mixed_latin_can_stay_uncommitted(text: str) -> bool:
    """先頭大文字の英単語と、そのあいだの半角スペースなら未確定のまま混ぜられる。"""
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


def _restore_hiragana_after_latin() -> bool:
    """Shift+英字で英数モードへ落ちた IME を、未確定のままひらがなへ戻す。"""
    target = _resolve_ime_target()
    if not target:
        return False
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
    try:
        for kind, payload in planned:
            started = True
            if kind == "jp":
                if in_alnum and not _restore_hiragana_after_latin():
                    logger.warning("OS IME uncommitted restore before japanese failed")
                    _cancel_ime_composition()
                    return False
                in_alnum = False
                ready, reason = ensure_ime_hiragana_ready()
                if (not ready) or (not send_romaji_keys(payload)):
                    logger.warning(
                        "OS IME uncommitted japanese failed reason=%s",
                        reason if not ready else "ime_romaji_send_failed",
                    )
                    _cancel_ime_composition()
                    return False
            elif kind == "latin":
                if not _send_latin_letters_uncommitted(payload):
                    logger.warning("OS IME uncommitted latin failed")
                    _cancel_ime_composition()
                    return False
                in_alnum = True
            elif kind == "space":
                if (not in_alnum) or (not _send_alnum_halfwidth_space()):
                    logger.warning("OS IME uncommitted space failed")
                    _cancel_ime_composition()
                    return False
            else:
                _cancel_ime_composition()
                return False
        if in_alnum and not _restore_hiragana_after_latin():
            logger.warning("OS IME uncommitted restore before convert failed")
            _cancel_ime_composition()
            return False
        time.sleep(_SPACE_WAIT_SEC)
        _send_vk(VK_SPACE)
        _wait_for_ime_settle()
        return True
    except Exception as e:
        logger.warning("OS IME uncommitted mixed failed: %s", e)
        if started:
            _cancel_ime_composition()
        return False


def try_feed_os_ime_mixed(text: str) -> bool:
    """先頭大文字の英字混在は未確定のまま 1 回変換する。それ以外は英字を貼り付ける。"""
    if mixed_latin_can_stay_uncommitted(text):
        return try_feed_os_ime_mixed_uncommitted(text)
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
    for idx, (kind, payload) in enumerate(prepared):
        if kind == "paste":
            if not _paste_committed_text(payload):
                if not inserted:
                    return False
                rest = "".join(p for _k, p in prepared[idx:])
                _paste_committed_text(rest)
                return True
            inserted = True
            # 貼り付け直後は IME 確定待ち。すぐローマ字を送ると末尾欠落や誤変換が起きやすい。
            time.sleep(0.08)
            continue
        ready, reason = ensure_ime_hiragana_ready()
        if (not ready) or (not send_romaji_then_space(payload)):
            logger.warning(
                "OS IME mixed japanese failed reason=%s inserted=%s",
                reason if not ready else "ime_romaji_send_failed",
                inserted,
            )
            if not inserted:
                return False
            # 残りはローマ字を送らず、元テキストの未挿入側を貼る。
            rest_src = _mixed_remaining_source(text, prepared, idx)
            _paste_committed_text(rest_src)
            return True
        inserted = True
    return True


def _mixed_remaining_source(
    original: str,
    prepared: list[tuple[str, str]],
    failed_idx: int,
) -> str:
    """失敗箇所以降に対応する原文断片。復元できないときは残り全体を返す。"""
    src = unicodedata.normalize("NFKC", original or "")
    segs = split_latin_japanese_segments(original) or []
    if failed_idx <= 0:
        return src
    consumed = 0
    built = 0
    for kind, tok in segs:
        piece = " " if kind == "space" else tok
        if built >= failed_idx:
            break
        consumed += len(piece)
        built += 1
    if consumed <= 0 or consumed > len(src):
        return "".join(p for _k, p in prepared[failed_idx:])
    return src[consumed:]


def try_feed_os_ime(text: str) -> bool:
    """成功したら True。失敗時は何も確定入力せず False（呼び出し側で貼り付け）。

    全文を 1 回の未確定文字列として送り、Space を 1 回だけ送る。Enter は送らない。
    先頭大文字の英字混在は英字も未確定のまま 1 回変換する。それ以外の英字混在は英字を貼り付ける。
    """
    src = text or ""
    if not src.strip():
        return False
    if not _text_allows_os_ime(src):
        logger.warning("OS IME paste fallback reason=%s", "ime_language_not_japanese")
        return False
    if len(src) > _IME_MAX_SOURCE_CHARS:
        logger.warning("OS IME paste fallback reason=%s", "ime_source_too_long")
        return False
    if has_latin_japanese_mix(src):
        return try_feed_os_ime_mixed(src)
    roma = prepare_ime_romaji(src)
    if not roma:
        logger.warning("OS IME paste fallback reason=%s", "ime_composition_unprepared")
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

    if not send_romaji_then_space(roma):
        logger.warning("OS IME romaji send failed; fallback to paste")
        return False
    return True


def inject_normal_text(text: str) -> bool:
    """通常入力。IME で送れたら True。フォールバック時は辞書を適用して Ctrl+V し False。

    単独発話のスラッシュ正規化だけは辞書より先に行い、IME も辞書も通さない。
    """
    from core.injector import inject_text

    t = text or ""
    if not t:
        return False
    try:
        from core.dictionary import spoken_slash_symbol

        slash = spoken_slash_symbol(t)
        if slash is not None:
            inject_text(slash)
            return True
    except Exception as e:
        logger.debug("slash symbol normalize: %s", e)
    try:
        if _text_allows_os_ime(t) and try_feed_os_ime(t):
            return True
    except Exception as e:
        logger.warning("OS IME feed error: %s", e)
    pasted = t
    try:
        from core.dictionary import dictionary_manager

        pasted = dictionary_manager.apply(t) or t
    except Exception as e:
        logger.debug("dictionary fallback apply: %s", e)
        pasted = t
    inject_text(pasted)
    return False
