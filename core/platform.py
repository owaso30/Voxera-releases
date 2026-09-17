"""
プラットフォーム抽象化レイヤー (Windows)

ホットキー登録・キー送信を統一 API で提供します。
"""
import logging

logger = logging.getLogger(__name__)

# Voxera は Windows 専用。後方互換のため定数を残す。
IS_WINDOWS = True

try:
    import keyboard as _keyboard_mod
    _HAS_KEYBOARD = True
except ImportError:
    _HAS_KEYBOARD = False
    logger.warning("keyboard library not found. Hotkeys will not work.")

# keyboard ライブラリが期待する名前（設定値 → hook 用）
_WIN_HOOK_ACTIVATION_NAME = {
    'escape': 'esc',
    'caps_lock': 'caps lock',
}


class HotkeyManager:
    """Windows 用ホットキー管理（keyboard ライブラリ）。"""

    def __init__(self):
        self._hooks = []

    def register_hotkey_win(self, modifier, activation_key, on_mod_press, on_mod_release,
                            on_key_press, on_key_release):
        """Windows 用ホットキー登録（keyboard ライブラリ）"""
        if not _HAS_KEYBOARD:
            logger.warning("keyboard library unavailable; hotkey not registered")
            return

        mod = (modifier or '').strip()
        act = _WIN_HOOK_ACTIVATION_NAME.get(activation_key, activation_key)

        if mod:
            if mod == 'left windows':
                from keyboard import KEY_DOWN, KEY_UP

                def win_hook_handler(event):
                    event_name = event.name.lower() if event.name else ''
                    is_win_key = False
                    for pattern in ('win', 'windows', 'cmd', 'command'):
                        if pattern in event_name:
                            is_win_key = True
                            break
                    if not is_win_key and hasattr(event, 'scan_code'):
                        if event.scan_code in (91, 92):
                            is_win_key = True
                    if is_win_key:
                        if event.event_type == KEY_DOWN:
                            on_mod_press(event)
                        elif event.event_type == KEY_UP:
                            on_mod_release(event)

                ref = _keyboard_mod.hook(win_hook_handler)
                self._hooks.append(ref)
            else:
                r1 = _keyboard_mod.on_press_key(mod, on_mod_press)
                r2 = _keyboard_mod.on_release_key(mod, on_mod_release)
                self._hooks.extend([r1, r2])

        r3 = _keyboard_mod.on_press_key(act, on_key_press)
        r4 = _keyboard_mod.on_release_key(act, on_key_release)
        self._hooks.extend([r3, r4])

    def unregister_all(self):
        """全ホットキーを解除"""
        if _HAS_KEYBOARD:
            for hook in self._hooks:
                try:
                    hook()
                except Exception:
                    pass
            try:
                _keyboard_mod.unhook_all()
            except Exception:
                pass
        self._hooks.clear()


def send_key(key_name: str):
    """Windows 向けキー送信。"""
    if not _HAS_KEYBOARD:
        logger.warning("No keyboard library available to send key: %s", key_name)
        return
    import keyboard
    keyboard.send(key_name)
