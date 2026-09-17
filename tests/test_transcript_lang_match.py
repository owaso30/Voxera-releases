"""core.transcript_lang_match のスクリプト一致・Whisper バイアス行。"""
from core.transcript_lang_match import (
    transcript_plausible_for_language,
    transcript_script_matches_for_live_inject,
    whisper_language_bias_line,
)


def test_whisper_bias_known_and_fallback():
    assert "日本語" in whisper_language_bias_line("ja")
    assert "中文" in whisper_language_bias_line("zh-cn")
    assert "English" in whisper_language_bias_line("en")
    assert "Deutsch" in whisper_language_bias_line("de")
    assert "English" in whisper_language_bias_line("xx-unknown")


def test_plausible_ja_zh_ko():
    assert transcript_plausible_for_language("ja", "こんにちは")
    assert not transcript_plausible_for_language("ja", "hello only")
    assert transcript_plausible_for_language("zh", "你好")
    assert not transcript_plausible_for_language("zh", "hello")
    assert transcript_plausible_for_language("ko", "안녕")
    assert transcript_plausible_for_language("ko", "hello")
    assert not transcript_plausible_for_language("ko", "你好")


def test_live_inject_script_stricter_than_proofreader():
    assert transcript_script_matches_for_live_inject("ko", "hello") is False
    assert transcript_script_matches_for_live_inject("ko", "안녕")
    assert transcript_script_matches_for_live_inject("ja", "こん")
    assert transcript_script_matches_for_live_inject("en", "hello")


def test_plausible_latin_langs_reject_pure_cjk():
    assert transcript_plausible_for_language("en", "hello")
    assert not transcript_plausible_for_language("en", "こんにちは")
    assert not transcript_plausible_for_language("de", "你好")


def test_plausible_ru():
    assert transcript_plausible_for_language("ru", "Привет")
    assert not transcript_plausible_for_language("ru", "你好")


def test_plausible_empty():
    assert not transcript_plausible_for_language("ja", "")
    assert not transcript_plausible_for_language("en", "   ")
