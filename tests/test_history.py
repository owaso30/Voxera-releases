from unittest.mock import MagicMock, patch

from core.history import HistoryManager


def test_add_transcription_creates_correct_entry(tmp_path):
    mock_settings = MagicMock()
    mock_settings.get.return_value = False

    with patch("core.settings.settings_manager", mock_settings):
        mgr = HistoryManager(max_entries=100)
        mgr.add_transcription("音声入力", "出力テキスト")

    assert len(mgr.history) == 1
    assert mgr.history[0]["type"] == "transcription"
    assert mgr.history[0]["voice_input"] == "音声入力"
    assert mgr.history[0]["output_text"] == "出力テキスト"
    assert "timestamp" in mgr.history[0]


def test_add_instruction_creates_correct_entry(tmp_path):
    mock_settings = MagicMock()
    mock_settings.get.return_value = False

    with patch("core.settings.settings_manager", mock_settings):
        mgr = HistoryManager(max_entries=100)
        mgr.add_instruction("選択テキスト", "音声指示", "処理後")

    assert len(mgr.history) == 1
    assert mgr.history[0]["type"] == "instruction"
    assert mgr.history[0]["selected_text"] == "選択テキスト"
    assert mgr.history[0]["voice_input"] == "音声指示"
    assert mgr.history[0]["output_text"] == "処理後"
    assert "timestamp" in mgr.history[0]


def test_get_history_returns_reverse_order(tmp_path):
    mock_settings = MagicMock()
    mock_settings.get.return_value = False

    with patch("core.settings.settings_manager", mock_settings):
        mgr = HistoryManager(max_entries=100)
        mgr.add_transcription("v1", "o1")
        mgr.add_transcription("v2", "o2")
        mgr.add_transcription("v3", "o3")

        result = mgr.get_history()
        assert len(result) == 3
        assert result[0]["voice_input"] == "v3"
        assert result[1]["voice_input"] == "v2"
        assert result[2]["voice_input"] == "v1"


def test_max_entries_limit(tmp_path):
    mock_settings = MagicMock()
    mock_settings.get.return_value = False

    with patch("core.settings.settings_manager", mock_settings):
        mgr = HistoryManager(max_entries=3)
        mgr.add_transcription("v1", "o1")
        mgr.add_transcription("v2", "o2")
        mgr.add_transcription("v3", "o3")
        mgr.add_transcription("v4", "o4")

        result = mgr.get_history()
        assert len(result) == 3
        assert result[0]["voice_input"] == "v4"
        assert result[1]["voice_input"] == "v3"
        assert result[2]["voice_input"] == "v2"


def test_privacy_mode_skips_saving(tmp_path):
    mock_settings = MagicMock()
    mock_settings.get.return_value = True

    with patch("core.settings.settings_manager", mock_settings):
        mgr = HistoryManager(max_entries=100)
        mgr.add_transcription("音声", "出力")

    assert len(mgr.history) == 0


def test_history_changed_listener(tmp_path):
    mock_settings = MagicMock()
    mock_settings.get.return_value = False
    calls = []

    with patch("core.settings.settings_manager", mock_settings):
        mgr = HistoryManager(max_entries=100)
        mgr.add_history_changed_listener(lambda: calls.append(1))
        mgr.add_transcription("a", "b")

    assert calls == [1]
