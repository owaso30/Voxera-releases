import pytest

from core.router import process_router
from core.settings import settings_manager

_ROUTER_TEST_SPECIAL_COMMANDS = {
    'enter': ['エンターキー'],
    'tab': ['タブキー'],
    'backspace': ['バックキー'],
}


@pytest.fixture(autouse=True)
def _router_test_special_commands(monkeypatch):
    """ローカル settings.json に依存せずルーター用のトリガー語を固定する。"""
    monkeypatch.setitem(settings_manager.settings, 'special_commands', dict(_ROUTER_TEST_SPECIAL_COMMANDS))


def test_text_without_commands_returns_single_text_action():
    result, normalized = process_router("こんにちは世界")
    assert result == [{'type': 'text', 'content': 'こんにちは世界'}]
    assert normalized == "こんにちは世界"


def test_text_command_text_splits_correctly():
    result, normalized = process_router("テスト エンターキー テスト")
    assert result == [
        {'type': 'text', 'content': 'テスト'},
        {'type': 'command', 'key': 'enter'},
        {'type': 'text', 'content': 'テスト'},
    ]
    assert normalized == "テスト エンターキー テスト"


def test_trigger_keywords_match_as_substring():
    result, normalized = process_router("テストエンターキーテスト")
    assert result == [
        {'type': 'text', 'content': 'テスト'},
        {'type': 'command', 'key': 'enter'},
        {'type': 'text', 'content': 'テスト'},
    ]
    assert normalized == "テストエンターキーテスト"


def test_multiple_commands_in_sequence():
    result, normalized = process_router("あタブキーいエンターキーう")
    assert result == [
        {'type': 'text', 'content': 'あ'},
        {'type': 'command', 'key': 'tab'},
        {'type': 'text', 'content': 'い'},
        {'type': 'command', 'key': 'enter'},
        {'type': 'text', 'content': 'う'},
    ]
    assert normalized == "あタブキーいエンターキーう"


def test_empty_input_returns_empty_list():
    result, normalized = process_router("")
    assert result == []
    assert normalized == ""


def test_punctuation_around_commands_removed():
    result, normalized = process_router("前、エンターキー。後")
    assert result == [
        {'type': 'text', 'content': '前'},
        {'type': 'command', 'key': 'enter'},
        {'type': 'text', 'content': '後'},
    ]
    assert normalized == "前エンターキー後"


def test_long_keywords_take_priority():
    result, normalized = process_router("あバックキーい")
    assert result == [
        {'type': 'text', 'content': 'あ'},
        {'type': 'command', 'key': 'backspace'},
        {'type': 'text', 'content': 'い'},
    ]
    assert normalized == "あバックキーい"


def test_command_only_strips_trailing_period():
    """Special commands のみのとき文末の英語句点も落とす（履歴・フォールバック用）。"""
    result, normalized = process_router("エンターキー.")
    assert result == [{'type': 'command', 'key': 'enter'}]
    assert normalized == "エンターキー"


def test_command_only_strips_trailing_after_proofread_style():
    result, normalized = process_router("エンターキー .")
    assert result == [{'type': 'command', 'key': 'enter'}]
    assert normalized == "エンターキー"


def test_spaces_around_keywords_not_injected_after_command():
    """キーワード前後のスペースは境界で落とし、コマンド実行直後に空白を入れない。"""
    result, _ = process_router("前 タブキー 後")
    assert result == [
        {'type': 'text', 'content': '前'},
        {'type': 'command', 'key': 'tab'},
        {'type': 'text', 'content': '後'},
    ]
