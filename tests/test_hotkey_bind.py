from core.hotkey_bind import hotkeys_conflict
from core.settings import SettingsManager


def test_default_paste_hotkey_is_unset():
    mgr = SettingsManager()
    assert mgr.get("hotkey_modifier") == "left alt"
    assert mgr.get("hotkey_key") == "left shift"
    assert mgr.get("hotkey_paste_modifier") == ""
    assert mgr.get("hotkey_paste_key") == ""


def test_old_settings_keep_record_hotkey_and_unset_paste():
    mgr = SettingsManager()
    mgr.apply_import_dict({"language": "ja", "hotkey_modifier": "left alt", "hotkey_key": "left shift"})
    assert mgr.get("hotkey_key") == "left shift"
    assert mgr.get("hotkey_paste_key") == ""


def test_conflicting_paste_hotkey_is_disabled_on_import():
    mgr = SettingsManager()
    mgr.apply_import_dict(
        {
            "hotkey_modifier": "left alt",
            "hotkey_key": "left shift",
            "hotkey_paste_modifier": "left shift",
            "hotkey_paste_key": "left alt",
        }
    )
    assert mgr.get("hotkey_modifier") == "left alt"
    assert mgr.get("hotkey_key") == "left shift"
    assert mgr.get("hotkey_paste_key") == ""


def test_hotkey_conflict_rules():
    assert hotkeys_conflict("left alt", "left shift", "left shift", "left alt")
    assert hotkeys_conflict("", "f8", "left alt", "f8")
    assert not hotkeys_conflict("left alt", "left shift", "left ctrl", "f8")
    assert not hotkeys_conflict("left alt", "left shift", "", "")
