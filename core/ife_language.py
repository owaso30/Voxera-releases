"""Windows IFELanguage による文脈付き読み取得。COM 失敗時は呼び出し側が pykakasi へ戻す。"""
from __future__ import annotations

import ctypes
import logging
import sys
import threading
import unicodedata
from ctypes import POINTER, byref, c_long, c_void_p, c_wchar_p
from typing import Any

logger = logging.getLogger(__name__)

IFE_CLSID = "{46B73C9C-0E62-41EE-86C0-2F8997777F48}"
IFE_LANGUAGE_IID = "{019F7152-E6DB-11D0-83C3-00C04FDDB82E}"
IFE_DICTIONARY_IID = "{019F7153-E6DB-11D0-83C3-00C04FDDB82E}"

_CLSCTX_INPROC_SERVER = 1
_thread = threading.local()


class GUID(ctypes.Structure):
    _fields_ = (
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    )


def _guid(text: str) -> GUID:
    guid = GUID()
    hr = ctypes.windll.ole32.CLSIDFromString(c_wchar_p(text), byref(guid))
    if hr:
        raise OSError(f"CLSIDFromString failed: {text} hr={hr}")
    return guid


def _vtbl_fn(punk: c_void_p, index: int, restype, *argtypes):
    vtbl = ctypes.cast(punk, POINTER(POINTER(c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, c_void_p, *argtypes)(vtbl[index])


class IfeLanguageSession:
    """Open 済み IFELanguage。GetPhonetic の start は SDK どおり 1 始まり。"""

    def __init__(self) -> None:
        self._ife = c_void_p()
        self._opened = False

    def open(self) -> bool:
        if sys.platform != "win32":
            return False
        ole32 = ctypes.windll.ole32
        ole32.CoInitialize(None)
        clsid = _guid(IFE_CLSID)
        iid = _guid(IFE_LANGUAGE_IID)
        punk = c_void_p()
        hr = ole32.CoCreateInstance(
            byref(clsid),
            None,
            _CLSCTX_INPROC_SERVER,
            byref(iid),
            byref(punk),
        )
        if hr or not punk.value:
            logger.info("IFELanguage CoCreateInstance failed hr=%s", hr)
            return False
        self._ife = punk
        open_fn = _vtbl_fn(self._ife, 3, c_long)
        hr_open = int(open_fn(self._ife) or 0)
        if hr_open:
            logger.info("IFELanguage Open failed hr=%s", hr_open)
            self.close()
            return False
        self._opened = True
        return True

    def close(self) -> None:
        if self._ife and self._ife.value:
            try:
                if self._opened:
                    close_fn = _vtbl_fn(self._ife, 4, c_long)
                    close_fn(self._ife)
            except Exception as e:
                logger.debug("IFELanguage Close failed: %s", e)
            try:
                release = _vtbl_fn(self._ife, 2, ctypes.c_ulong)
                release(self._ife)
            except Exception as e:
                logger.debug("IFELanguage Release failed: %s", e)
        self._ife = c_void_p()
        self._opened = False

    def get_phonetic(self, text: str, start: int = 1, length: int = -1) -> str | None:
        """text の 1 始まり start から length 文字の読み。失敗時 None。"""
        if not self._opened or not self._ife or not text:
            return None
        oleaut32 = ctypes.windll.oleaut32
        oleaut32.SysAllocString.restype = c_void_p
        oleaut32.SysAllocString.argtypes = [c_wchar_p]
        oleaut32.SysFreeString.argtypes = [c_void_p]
        src = ctypes.c_void_p()
        out = ctypes.c_void_p()
        try:
            src = oleaut32.SysAllocString(text)
            if not src:
                return None
            get_phonetic = _vtbl_fn(
                self._ife,
                7,
                c_long,
                c_void_p,
                c_long,
                c_long,
                POINTER(c_void_p),
            )
            hr = int(get_phonetic(self._ife, src, int(start), int(length), byref(out)) or 0)
            if hr or not out.value:
                return None
            value = ctypes.wstring_at(out.value)
            return value if value else None
        except Exception as e:
            logger.debug("IFELanguage GetPhonetic failed: %s", e)
            return None
        finally:
            try:
                if out.value:
                    oleaut32.SysFreeString(out)
            except Exception:
                pass
            try:
                if src:
                    oleaut32.SysFreeString(src)
            except Exception:
                pass


def _session() -> IfeLanguageSession | None:
    sess = getattr(_thread, "ife", None)
    if sess is not None:
        return sess if sess._opened else None
    sess = IfeLanguageSession()
    if not sess.open():
        sess.close()
        _thread.ife = sess
        return None
    _thread.ife = sess
    return sess


def ife_get_phonetic(text: str, start: int = 1, length: int = -1) -> str | None:
    """利用可能なときだけ IFELanguage の読みを返す。"""
    if sys.platform != "win32":
        return None
    src = text or ""
    if not src:
        return ""
    sess = _session()
    if sess is None:
        return None
    return sess.get_phonetic(src, start=start, length=length)


def probe_ife_language() -> dict[str, Any]:
    """生成と実 GetPhonetic を一度測る。"""
    result: dict[str, Any] = {
        "created": False,
        "get_phonetic": False,
        "error": "",
        "sample": "",
        "elapsed_ms": 0.0,
        "iid": IFE_LANGUAGE_IID,
    }
    import time

    t0 = time.perf_counter()
    try:
        sess = IfeLanguageSession()
        created = sess.open()
        result["created"] = created
        if created:
            sample = sess.get_phonetic("活動拠点") or ""
            result["sample"] = sample
            result["get_phonetic"] = bool(sample) and "かつどう" in unicodedata.normalize("NFKC", sample)
            if not result["get_phonetic"]:
                result["error"] = "GetPhonetic returned empty or unexpected sample"
        else:
            result["error"] = "IFELanguage unavailable"
        sess.close()
    except Exception as e:
        result["error"] = str(e)
    result["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    return result
