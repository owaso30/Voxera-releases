"""
画面認識モジュール

アクティブウィンドウのテキストを取得し、動的な辞書コンテキストとして活用する。
「今、画面に表示されている単語」の認識優先度を一時的に高めることで、
固有名詞や専門用語の認識精度を向上させる。
"""
import logging
import re

logger = logging.getLogger(__name__)

# 結果の最大語数 (長い単語を優先)
_MAX_WORDS = 100


def get_foreground_window_title() -> str:
    try:
        import win32gui

        hwnd = win32gui.GetForegroundWindow()
        if hwnd:
            return str(win32gui.GetWindowText(hwnd) or "")
    except Exception:
        pass
    return ""


def get_screen_context_words() -> list[str]:
    """アクティブウィンドウから表示テキストを取得し、単語リストを返す。"""
    try:
        words = _get_windows_screen_context()
    except Exception as e:
        logger.debug("Screen context error: %s", e)
        words = []
    try:
        from core.stt_prompt_hints import app_kind_hint_words, sanitize_hint_word

        extra = app_kind_hint_words(get_foreground_window_title())
        cleaned: list[str] = []
        seen: set[str] = set()
        for w in list(words) + extra:
            s = sanitize_hint_word(w)
            if s and s not in seen:
                seen.add(s)
                cleaned.append(s)
        return cleaned[:_MAX_WORDS]
    except Exception:
        return list(words)[:_MAX_WORDS]


def _get_windows_screen_context() -> list[str]:
    """Windows でアクティブウィンドウのテキストを取得する。"""
    words: set[str] = set()

    # 1) pywinauto UIA でフォーカス要素のテキストを取得
    try:
        from pywinauto import Desktop

        desktop = Desktop(backend="uia")
        focus = desktop.focused_control()

        if focus:
            text = _get_control_text(focus)
            if text:
                words.update(_extract_words(text))
            try:
                for child in focus.descendants():
                    child_text = _get_control_text(child)
                    if child_text:
                        words.update(_extract_words(child_text))
            except Exception:
                pass
    except ImportError:
        pass
    except Exception:
        pass

    # 2) pywin32 でウィンドウタイトルのみ取得 (フォールバック)
    if not words:
        try:
            import win32gui
            hwnd = win32gui.GetForegroundWindow()
            if hwnd:
                title = win32gui.GetWindowText(hwnd)
                if title:
                    words.update(_extract_words(title))
        except ImportError:
            pass

    return sorted(words, key=len, reverse=True)[:_MAX_WORDS]


def _get_control_text(control) -> str:
    """pywinauto コントロールからテキストを安全に取得する。"""
    try:
        if hasattr(control, 'get_value'):
            return str(control.get_value() or "")
        if hasattr(control, 'window_text'):
            return str(control.window_text() or "")
        if hasattr(control, 'element_info') and control.element_info:
            return str(getattr(control.element_info, 'name', '') or "")
    except Exception:
        pass
    return ""


def _extract_words(text: str) -> set[str]:
    """テキストから単語を抽出する（2 文字以上、記号除去）。"""
    if not text or len(text) > 10000:
        return set()

    words: set[str] = set()
    # 日本語: 連続するひらがな・カタカナ・漢字
    words.update(re.findall(r'[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]{2,}', text))
    # 英語: 英数字とアンダースコア・ハイフン
    words.update(re.findall(r'[a-zA-Z0-9_\-]{2,}', text))
    return words
