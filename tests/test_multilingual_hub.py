"""多言語ハブ: プロンプト構築とレジスタ定義。"""
from core.multilingual_hub import (
    REGISTER_INSTRUCTIONS,
    TARGET_LANGUAGE_NAMES,
    build_system_prompt,
    build_user_message,
    normalize_register,
)


def test_register_ids_are_four_style_presets():
    assert set(REGISTER_INSTRUCTIONS) == {"neutral", "casual", "academic", "bullets"}


def test_normalize_register_migrates_legacy_ids():
    assert normalize_register("formal_email") == "neutral"
    assert normalize_register("brief_slack") == "casual"
    assert normalize_register("unknown") == "neutral"


def test_build_system_prompt_contains_target_name_and_language_rule():
    s = build_system_prompt("en", "neutral")
    assert "English" in s
    assert "entirely in English" in s
    assert "professional" in s.lower() or "work" in s.lower()

    s_ja = build_system_prompt("ja", "casual")
    assert "Japanese" in s_ja
    assert "entirely in Japanese" in s_ja


def test_build_system_prompt_bullets_requires_target_language():
    s = build_system_prompt("en", "bullets")
    assert "bullet" in s.lower()
    assert "entirely in English" in s
    assert "never in the spoken/source language" in s


def test_build_system_prompt_rewrite_mode():
    s = build_system_prompt("en", "neutral", rewrite=True)
    assert "Rewrite the given text" in s
    assert "entirely in English" in s


def test_build_user_message_is_trimmed_transcript():
    u = build_user_message("  こんにちは  ")
    assert u == "こんにちは"


def test_target_language_names_has_core_locales():
    assert TARGET_LANGUAGE_NAMES["en"] == "English"
    assert TARGET_LANGUAGE_NAMES["ja"] == "Japanese"
