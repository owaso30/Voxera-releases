from unittest.mock import patch

from core.settings import SettingsManager, SETTINGS_FILE, SUPPORTED_LANGUAGES


def test_default_settings_when_no_file_exists(tmp_path):
    settings_file = tmp_path / "settings.json"
    with patch("core.settings.SETTINGS_FILE", str(settings_file)):
        mgr = SettingsManager()
        assert mgr.get("language") == "ja"
        assert mgr.get("privacy_mode") is False
        assert mgr.get("llm_model") == "gpt-4o-mini"


def test_apply_import_dict_loads_values(tmp_path):
    settings_file = tmp_path / "settings.json"
    with patch("core.settings.SETTINGS_FILE", str(settings_file)):
        mgr = SettingsManager()
        mgr.apply_import_dict({"language": "en", "privacy_mode": True})
        assert mgr.get("language") == "en"
        assert mgr.get("privacy_mode") is True
        assert mgr.get("unknown_key", "default") == "default"


def test_set_updates_memory(tmp_path):
    settings_file = tmp_path / "settings.json"
    with patch("core.settings.SETTINGS_FILE", str(settings_file)):
        mgr = SettingsManager()
        mgr.set("language", "zh")
        assert mgr.get("language") == "zh"


def test_get_language_code():
    with patch("core.settings.SETTINGS_FILE", "/nonexistent/settings.json"):
        mgr = SettingsManager()
        mgr.settings["language"] = "ja"
        assert mgr.get_language_code() == "ja"
        mgr.settings["language"] = "en"
        assert mgr.get_language_code() == "en"
        mgr.settings["language"] = "auto"
        assert mgr.get_language_code() == "ja"
        mgr.settings["language"] = "invalid"
        assert mgr.get_language_code() == "ja"


def test_fixed_settings_always_applied_on_import(tmp_path):
    """UI から外した項目はクラウド値に関係なく固定。"""
    settings_file = tmp_path / "settings.json"
    with patch("core.settings.SETTINGS_FILE", str(settings_file)):
        mgr = SettingsManager()
        mgr.apply_import_dict(
            {
                "live_transcribe_interval_sec": 0,
                "live_transcribe_max_window_sec": 99,
                "auto_proofread": True,
            }
        )
        assert mgr.get("live_transcribe_interval_sec") == 15
        assert mgr.get("live_transcribe_max_window_sec") == 45
        assert mgr.get("auto_proofread") is False


def test_auto_language_in_import_becomes_ja(tmp_path):
    """旧設定の auto は ja に正規化される。"""
    settings_file = tmp_path / "settings.json"
    settings_file.parent.mkdir(parents=True, exist_ok=True)
    with patch("core.settings.SETTINGS_FILE", str(settings_file)):
        mgr = SettingsManager()
        mgr.apply_import_dict({"language": "auto"})
        assert mgr.get("language") == "ja"


def test_unsupported_language_in_import_resets_to_ja(tmp_path):
    """UI から外した言語コードが渡されれば apply_import_dict で ja に直す。"""
    settings_file = tmp_path / "settings.json"
    settings_file.parent.mkdir(parents=True, exist_ok=True)
    with patch("core.settings.SETTINGS_FILE", str(settings_file)):
        mgr = SettingsManager()
        mgr.apply_import_dict({"language": "it"})
        assert mgr.get("language") == "ja"
    assert "it" not in SUPPORTED_LANGUAGES
