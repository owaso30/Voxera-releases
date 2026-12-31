"""録音ホットキーの正規化と、二重発火する組み合わせの判定。"""
from __future__ import annotations


def normalize_hotkey_part(value: object) -> str:
    return str(value or "").strip().lower()


def hotkey_keyset(modifier: object, key: object) -> frozenset[str]:
    mod = normalize_hotkey_part(modifier)
    act = normalize_hotkey_part(key)
    keys = {part for part in (mod, act) if part}
    return frozenset(keys)


def hotkey_enabled(modifier: object, key: object) -> bool:
    return bool(normalize_hotkey_part(key))


def hotkeys_conflict(
    left_modifier: object,
    left_key: object,
    right_modifier: object,
    right_key: object,
) -> bool:
    """同一組み合わせ、逆順、単独キーとそれを含む同時押しは衝突とみなす。"""
    if not hotkey_enabled(left_modifier, left_key):
        return False
    if not hotkey_enabled(right_modifier, right_key):
        return False
    left = hotkey_keyset(left_modifier, left_key)
    right = hotkey_keyset(right_modifier, right_key)
    if not left or not right:
        return False
    return left == right or left <= right or right <= left
