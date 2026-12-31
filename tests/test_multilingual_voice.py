"""
多言語の音声転写（Whisper language パラメータ）と、
選択テキストに対する音声指示（カスタム指示のルール適用）のテスト。

実 API は呼ばずモックで検証する。
"""
from __future__ import annotations

import pytest

from core.custom_instructions import CustomInstructionsManager
from core.proofreader import text_proofreader
from core.settings import SUPPORTED_LANGUAGES, settings_manager


@pytest.fixture
def isolated_instructions() -> CustomInstructionsManager:
    """ファイル I/O なしの CustomInstructionsManager。"""
    m = CustomInstructionsManager.__new__(CustomInstructionsManager)
    m.instructions = {'global': [], 'app_specific': {}}
    m.save = lambda: None  # type: ignore[assignment, misc]
    m.load = lambda: None  # type: ignore[assignment, misc]
    return m


@pytest.mark.parametrize(
    'lang_key,expected_code',
    [
        ('ja', 'ja'),
        ('en', 'en'),
        ('zh', 'zh'),
        ('ko', 'ko'),
        ('de', 'de'),
        ('fr', 'fr'),
        ('es', 'es'),
        ('pt', 'pt'),
        ('ru', 'ru'),
    ],
)
def test_get_language_code_for_transcription(lang_key: str, expected_code: str, monkeypatch):
    """設定の言語キーが Whisper 用コードに対応すること。"""
    assert lang_key in SUPPORTED_LANGUAGES
    monkeypatch.setitem(settings_manager.settings, 'language', lang_key)
    assert settings_manager.get_language_code() == expected_code


@pytest.mark.parametrize(
    'language,selected,voice_instruction,expected_substring',
    [
        ('en', 'Hello World', 'always lowercase', 'hello world'),
        ('en', 'hello world', 'always uppercase', 'HELLO WORLD'),
        # ルール置換は辞書の小文字形で返る（先頭大文字は維持しない）
        ('de', 'Organize the center', 'UK spelling', 'organise the centre'),
        # 全角読点・句点は「句読点なし」で除去される（欧文カンマのみの文は対象外）
        ('fr', 'Bonjour，monde。', 'no punctuation', 'Bonjour'),
        ('ja', 'こんにちは、世界。', '句読点なし', 'こんにちは'),
    ],
)
def test_voice_instruction_on_selected_text_rule_based(
    language: str,
    selected: str,
    voice_instruction: str,
    expected_substring: str,
    isolated_instructions: CustomInstructionsManager,
    monkeypatch,
):
    """選択テキストに、転写された「音声指示」文字列をルールベースで適用できること。"""
    monkeypatch.setitem(settings_manager.settings, 'language', language)
    out = isolated_instructions.apply_instructions(selected, voice_instruction)
    assert expected_substring in out


def test_voice_instruction_spanish_uppercase(isolated_instructions: CustomInstructionsManager, monkeypatch):
    monkeypatch.setitem(settings_manager.settings, 'language', 'es')
    out = isolated_instructions.apply_instructions('hola', 'always uppercase')
    assert out == 'HOLA'


def test_polish_local_removes_english_fillers(monkeypatch):
    """英語設定でローカル整形時にフィラー語を除けること。"""
    monkeypatch.setitem(settings_manager.settings, 'language', 'en')
    out = text_proofreader.polish_local_only('Um hello uh world')
    assert 'hello' in out.lower()
    assert 'world' in out.lower()
    assert 'um' not in out.lower().split()
    assert 'uh' not in out.lower().split()


def test_polish_local_chinese_punctuation_cleanup(monkeypatch):
    """中国語設定で読点まわりの空白を整理できること。"""
    monkeypatch.setitem(settings_manager.settings, 'language', 'zh')
    out = text_proofreader.polish_local_only('你好 ， 世界')
    assert ' ，' not in out
    assert '你好' in out


def test_polish_local_korean_combines_western_spacing(monkeypatch):
    """韓国語設定で欧文句読点ルールが効くこと（混在文向け）。"""
    monkeypatch.setitem(settings_manager.settings, 'language', 'ko')
    out = text_proofreader.polish_local_only('hello,world')
    assert 'hello, world' in out or out == 'Hello, world'


def test_polish_local_ja_preserves_trailing_comma_continuation(monkeypatch):
    """因果の続きが来る文末「、」を無理に「。」にしない（使用すると、副作用が…）。"""
    monkeypatch.setitem(settings_manager.settings, 'language', 'ja')
    s = '大量または長期にわたって使用すると、'
    out = text_proofreader.polish_local_only(s)
    assert not out.endswith('。')
    assert not out.endswith('、')
    assert '使用すると' in out


def test_polish_local_ja_no_period_after_long_question_phrase(monkeypatch):
    """読点入りの長い疑問文の末尾に「。」を重ねて「?。」「？。」にしない。"""
    monkeypatch.setitem(settings_manager.settings, 'language', 'ja')
    s = "明日の会議で使うファイル名は、この連番表でよいですか？"
    out = text_proofreader.polish_local_only(s)
    assert out == s
    assert "？。" not in out
