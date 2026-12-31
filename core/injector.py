"""
テキスト注入モジュール

選択テキストの取得、テキストの削除・置換・注入、キー入力の送信などを処理する。

高速選択テキスト取得:
  - Windows: UI Automation (UIA) — COM vtable 直接呼び出し（フォーカス要素）
  - フォールバック: クリップボード経由 (Ctrl+C)
"""
import ctypes
import logging
import traceback as _tb
import pyperclip
import time
from core.platform import send_key

logger = logging.getLogger(__name__)


class InjectionError(Exception):
    """クリップボード経由の貼り付けやキー送信が失敗したとき（他プロセスのブロック等）。"""


# ---------------------------------------------------------------------------
# 定数
# ---------------------------------------------------------------------------
CLIPBOARD_MARKER = '__SELECTION_MARKER_'
CLIPBOARD_WAIT_INTERVAL = 0.02
CLIPBOARD_MAX_WAIT = 0.8
_CLIPBOARD_RESTORE_RETRIES = 3


# ---------------------------------------------------------------------------
# クリップボード ユーティリティ
# ---------------------------------------------------------------------------

def cleanup_clipboard_markers() -> None:
    """クリップボードに残った内部マーカーを除去する。"""
    try:
        current = pyperclip.paste()
        if CLIPBOARD_MARKER in current:
            pyperclip.copy('')
            time.sleep(CLIPBOARD_WAIT_INTERVAL)
    except Exception:
        pass


def _restore_clipboard(original: str) -> None:
    """クリップボードを元の内容に復元する。"""
    for _ in range(_CLIPBOARD_RESTORE_RETRIES):
        try:
            pyperclip.copy(original)
            time.sleep(CLIPBOARD_WAIT_INTERVAL)
            return
        except Exception:
            time.sleep(0.03)


# ---------------------------------------------------------------------------
# 修飾キー状態チェック (プラットフォーム別)
# ---------------------------------------------------------------------------

# Win32 仮想キーコード — 修飾キー群 (LWin, RWin, LShift, RShift, LCtrl, RCtrl, LAlt, RAlt)
_MODIFIER_VKS = [0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5]

def _modifiers_released() -> bool:
    """全修飾キーが離されているか確認する。"""
    return all(
        not (ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
        for vk in _MODIFIER_VKS
    )


# ===========================================================================
# Windows: UI Automation による選択テキスト取得
#
# キーストロークを一切送信せず、COM vtable を低レベルで呼び出す。
#   IUIAutomation            — vtable[8]  = GetFocusedElement
#   IUIAutomationElement     — vtable[14] = GetCurrentPatternAs
#   IUIAutomationTextPattern — vtable[5]  = GetSelection
#   IUIAutomationTextRange   — vtable[5]  = CompareEndpoints, [12] = GetText
#   IUIAutomationTextRangeArray — vtable[3] = get_Length, [4] = GetElement
# ===========================================================================

class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


_CLSID_CUIAutomation = _GUID(
    0xff48dba4, 0x60ef, 0x4201,
    (ctypes.c_ubyte * 8)(0xaa, 0x87, 0x54, 0x10, 0x3e, 0xef, 0x59, 0x4e))
_IID_IUIAutomation = _GUID(
    0x30cbe57d, 0xd9d0, 0x452a,
    (ctypes.c_ubyte * 8)(0xab, 0x13, 0x7a, 0xc5, 0xac, 0x48, 0x25, 0xee))
_IID_IUIAutomationTextPattern = _GUID(
    0x32eba289, 0x3583, 0x42c9,
    (ctypes.c_ubyte * 8)(0x9c, 0x59, 0x3b, 0x6d, 0x9a, 0x1e, 0x9b, 0x6a))
_UIA_TextPatternId = 10014

_PTR_BYTES = ctypes.sizeof(ctypes.c_void_p)
_PTR_MAX_SIGNED = (1 << (_PTR_BYTES * 8 - 1)) - 1
_PTR_WRAP = 1 << (_PTR_BYTES * 8)

_SysFreeString = ctypes.windll.oleaut32.SysFreeString
_SysFreeString.argtypes = [ctypes.c_void_p]
_SysFreeString.restype = None


def _sp(v):
    """unsigned ptr -> signed (PyLong_AsLongLong overflow 回避)"""
    if isinstance(v, int) and v > _PTR_MAX_SIGNED:
        return v - _PTR_WRAP
    return v


def _read_ptr(addr):
    return ctypes.c_void_p.from_address(_sp(addr)).value or 0


def _vtfn(this, index, restype, *argtypes):
    """COM vtable[index] の関数ポインタを呼び出し可能オブジェクトとして返す"""
    vt_addr = _read_ptr(this.value)
    fn_addr = _read_ptr(vt_addr + index * _PTR_BYTES)
    proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return proto(_sp(fn_addr))


def _com_release(com_ptr):
    """IUnknown::Release (vtable[2])"""
    if com_ptr and com_ptr.value:
        try:
            _vtfn(com_ptr, 2, ctypes.c_ulong)(_sp(com_ptr.value))
        except Exception:
            pass


def _get_range_text(rng) -> str | None:
    """IUIAutomationTextRange::GetText (vtable[12])"""
    bstr = ctypes.c_void_p()
    hr = _vtfn(rng, 12, ctypes.HRESULT,
               ctypes.c_int, ctypes.POINTER(ctypes.c_void_p))(
        _sp(rng.value), -1, ctypes.byref(bstr))
    if hr < 0 or not bstr.value:
        return None
    text = ctypes.wstring_at(_sp(bstr.value))
    try:
        _SysFreeString(bstr.value)
    except Exception:
        pass
    return text


def _get_selection_via_uia() -> tuple[str | None, bool]:
    """Windows UI Automation で選択テキストを取得する（キー操作ゼロ）。"""
    try:
        ctypes.windll.ole32.CoInitialize(None)

        uia = ctypes.c_void_p()
        hr = ctypes.windll.ole32.CoCreateInstance(
            ctypes.byref(_CLSID_CUIAutomation), None, 1,
            ctypes.byref(_IID_IUIAutomation), ctypes.byref(uia))
        if hr < 0 or not uia.value:
            return None, False

        try:
            elem = ctypes.c_void_p()
            hr = _vtfn(uia, 8, ctypes.HRESULT,
                       ctypes.POINTER(ctypes.c_void_p))(
                _sp(uia.value), ctypes.byref(elem))
            if hr < 0 or not elem.value:
                return None, False

            try:
                pat = ctypes.c_void_p()
                hr = _vtfn(elem, 14, ctypes.HRESULT,
                           ctypes.c_int, ctypes.POINTER(_GUID),
                           ctypes.POINTER(ctypes.c_void_p))(
                    _sp(elem.value), _UIA_TextPatternId,
                    ctypes.byref(_IID_IUIAutomationTextPattern),
                    ctypes.byref(pat))
                if hr < 0 or not pat.value:
                    return None, False

                try:
                    arr = ctypes.c_void_p()
                    hr = _vtfn(pat, 5, ctypes.HRESULT,
                               ctypes.POINTER(ctypes.c_void_p))(
                        _sp(pat.value), ctypes.byref(arr))
                    if hr < 0 or not arr.value:
                        return None, True

                    try:
                        cnt = ctypes.c_int(0)
                        _vtfn(arr, 3, ctypes.HRESULT,
                              ctypes.POINTER(ctypes.c_int))(
                            _sp(arr.value), ctypes.byref(cnt))
                        if cnt.value == 0:
                            return None, True

                        rng = ctypes.c_void_p()
                        hr = _vtfn(arr, 4, ctypes.HRESULT,
                                   ctypes.c_int,
                                   ctypes.POINTER(ctypes.c_void_p))(
                            _sp(arr.value), 0, ctypes.byref(rng))
                        if hr < 0 or not rng.value:
                            return None, True

                        try:
                            cmp = ctypes.c_int(-1)
                            _vtfn(rng, 5, ctypes.HRESULT,
                                  ctypes.c_int, ctypes.c_void_p,
                                  ctypes.c_int,
                                  ctypes.POINTER(ctypes.c_int))(
                                _sp(rng.value), 0, _sp(rng.value), 1,
                                ctypes.byref(cmp))
                            if cmp.value == 0:
                                return None, True

                            sel_text = _get_range_text(rng)
                            result = sel_text.strip() if sel_text and sel_text.strip() else None
                            if not result:
                                return None, True

                            logger.debug("UIA: selection detected (%d chars)", len(result))
                            return result, True
                        finally:
                            _com_release(rng)
                    finally:
                        _com_release(arr)
                finally:
                    _com_release(pat)
            finally:
                _com_release(elem)
        finally:
            _com_release(uia)
    except Exception as e:
        logger.debug("UIA exception: %s\n%s", e, _tb.format_exc())
        return None, False


# ---------------------------------------------------------------------------
# 選択テキスト取得 (公開 API)
# ---------------------------------------------------------------------------

def _is_likely_auto_copied_line(text: str) -> bool:
    """VS Code / Cursor 等のエディタが選択なし Ctrl+C で行全体をコピーする偽陽性を検出する。"""
    if not text.endswith('\n'):
        return False
    without_trailing = text.rstrip('\r\n')
    return '\n' not in without_trailing and '\r' not in without_trailing


def get_selected_text_fast() -> str | None:
    """UI Automation のみで選択テキストを取得する（キーストロークなし・高速）。"""
    for attempt in range(4):
        result, _ = _get_selection_via_uia()
        if result:
            return result
        if attempt < 3:
            time.sleep(0.02)
    return None


def get_selected_text() -> str | None:
    """選択テキストを取得する。

    まず UI Automation を試し、失敗時はクリップボード経由 (Ctrl+C) にフォールバックする。
    """
    result, _ = _get_selection_via_uia()
    if result:
        return result

    # クリップボード経由のフォールバック
    if not _modifiers_released():
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline:
            time.sleep(0.02)
            if _modifiers_released():
                break

    original_clipboard = ''
    try:
        original_clipboard = pyperclip.paste()
    except Exception:
        pass

    try:
        pyperclip.copy('')
        time.sleep(0.05)

        send_key('ctrl+c')
        time.sleep(0.1)

        elapsed = 0.0
        selected_text_result = None
        while elapsed < CLIPBOARD_MAX_WAIT:
            time.sleep(0.03)
            elapsed += 0.03
            content = pyperclip.paste()
            if content and content.strip() and CLIPBOARD_MARKER not in content:
                selected_text_result = content
                break

        return selected_text_result

    except Exception as e:
        logger.debug("Error getting selected text: %s", e)
        return None

    finally:
        _restore_clipboard(original_clipboard)


# ---------------------------------------------------------------------------
# テキスト操作 (削除 / 置換 / 注入)
# ---------------------------------------------------------------------------

def delete_selected_text(selected_text: str) -> None:
    """選択テキストを削除する（Delete キー送信）。

    引数 selected_text は空チェック用。内容は使用しない（互換性のため保持）。
    """
    if not selected_text:
        return
    try:
        send_key('delete')
    except Exception as e:
        logger.error("delete_selected_text: send_key failed: %s", e, exc_info=True)
        raise InjectionError(str(e)) from e
    time.sleep(0.05)


def replace_selected_text(new_text: str, selected_text: str) -> None:
    """選択範囲を新テキストで置き換える。

    選択中は貼り付けだけで置換できる。先に Delete すると Composer 等で全文選択時に
    内容が消えたままになることがあるため、Delete は送らない。
    """
    if not selected_text:
        return
    if new_text:
        inject_text(new_text)
    else:
        delete_selected_text(selected_text)


def inject_text(text: str) -> None:
    """クリップボード経由でテキストを注入する。

    日本語 IME 環境ではキー入力よりクリップボード貼り付けが安定する。
    """
    if not text:
        return

    cleanup_clipboard_markers()

    try:
        pyperclip.copy(text)
        time.sleep(0.03)
        pasted = pyperclip.paste()
        if CLIPBOARD_MARKER in (pasted or ""):
            cleanup_clipboard_markers()
            pyperclip.copy(text)
            time.sleep(0.03)
            pasted = pyperclip.paste()
        if pasted != text:
            raise InjectionError("clipboard write mismatch")
    except InjectionError:
        raise
    except Exception as e:
        logger.error("inject_text: clipboard write failed: %s", e, exc_info=True)
        raise InjectionError(str(e)) from e

    try:
        send_key('ctrl+v')
    except Exception as e:
        logger.error("inject_text: paste (ctrl+v) failed: %s", e, exc_info=True)
        raise InjectionError(str(e)) from e
    time.sleep(0.03)

    try:
        pyperclip.copy('')
        time.sleep(0.01)
    except Exception:
        pass


def inject_key(key_name: str) -> None:
    """キー入力を送信する。"""
    try:
        send_key(key_name)
    except Exception as e:
        logger.error("inject_key(%s) failed: %s", key_name, e, exc_info=True)
        raise InjectionError(str(e)) from e
    time.sleep(0.02)


def perform_backspace(count: int) -> None:
    """Backspace キーを count 回送信する。"""
    for _ in range(count):
        try:
            send_key('backspace')
        except Exception as e:
            logger.error("perform_backspace: send_key failed: %s", e, exc_info=True)
            raise InjectionError(str(e)) from e
        time.sleep(0.01)


# ---------------------------------------------------------------------------
# テキスト変換
# ---------------------------------------------------------------------------

def transform_text(text: str, transform_type: str) -> str:
    """テキストを指定タイプで変換する。

    transform_type: 'list' | 'numbered_list' | 'uppercase' | 'lowercase' | 'title_case'
    """
    if not text:
        return text

    if transform_type == 'list':
        return '\n'.join(f"- {ln.strip()}" for ln in text.split('\n') if ln.strip())

    if transform_type == 'numbered_list':
        lines = [ln.strip() for ln in text.split('\n') if ln.strip()]
        return '\n'.join(f"{i}. {ln}" for i, ln in enumerate(lines, 1))

    if transform_type == 'uppercase':
        return text.upper()

    if transform_type == 'lowercase':
        return text.lower()

    if transform_type == 'title_case':
        return ' '.join(
            w.capitalize() if w and w[0].isalpha() else w
            for w in text.split()
        )

    return text


# ---------------------------------------------------------------------------
# アクション実行
# ---------------------------------------------------------------------------

def execute_actions(actions: list[dict], delete_count: int = 0) -> None:
    """アクションリストを順次実行する。

    アクションタイプ:
        'text'      — テキストを注入
        'command'   — キー入力を送信
        'backspace' — Backspace を送信
        'transform' — テキストを変換して注入
    """
    if delete_count > 0:
        perform_backspace(delete_count)

    i = 0
    while i < len(actions):
        action = actions[i]
        action_type = action.get('type')

        if action_type == 'text':
            inject_text((action.get('content') or ''))

        elif action_type == 'command':
            inject_key(action.get('key') or '')

        elif action_type == 'backspace':
            perform_backspace(action.get('count', 1))

        elif action_type == 'transform':
            target_text = action.get('target')
            if target_text is None and i > 0 and actions[i - 1].get('type') == 'text':
                target_text = actions[i - 1]['content']
                actions.pop(i - 1)
                i -= 1
            if target_text:
                inject_text(transform_text(target_text, action.get('action', '')))

        else:
            logger.warning("Unknown action type: %s", action_type)

        i += 1

    try:
        pyperclip.copy('')
        time.sleep(0.01)
    except Exception:
        pass
