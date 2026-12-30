"""画面語 → STT prompt ヒント: 上限・重複除去・サニタイズ・空フォールバック。"""
from core.dictionary import DictionaryManager
from core.stt_prompt_hints import (
    MAX_HINT_CHARS,
    merge_prompt_hint_words,
    sanitize_hint_word,
    select_screen_hint_words,
)
from core.transcriber import _finalize_whisper_prompt


def test_sanitize_drops_control_url_email_and_short_tokens():
    assert sanitize_hint_word("ab") == "ab"
    assert sanitize_hint_word("a") == ""
    assert sanitize_hint_word("https://example.com") == ""
    assert sanitize_hint_word("user@example.com") == ""
    assert sanitize_hint_word("語\x00彙") == "語彙"
    assert sanitize_hint_word("12345") == ""


def test_select_dedupes_and_respects_length_budget():
    words = ["齋藤", "齋藤", "画面コンテキスト用語ABC", "固有名詞テスト"] + [
        f"用語{i:02d}番号" for i in range(40)
    ]
    picked = select_screen_hint_words(words)
    assert picked.count("齋藤") == 1
    assert len("、".join(picked)) <= MAX_HINT_CHARS + 8
    assert len(picked) <= 24


def test_empty_screen_words_fallback():
    assert merge_prompt_hint_words(None) == []
    assert merge_prompt_hint_words([]) == []
    m = DictionaryManager()
    m.recognition_words = []
    m.screen_context_enabled = True
    assert m.get_recognition_prompt(screen_words=[], whisper_language="ja") == ""
    assert m.get_recognition_prompt(screen_words=None, whisper_language="ja") == ""


def test_prompt_includes_sanitized_screen_words_not_secrets():
    m = DictionaryManager()
    m.recognition_words = ["辞書語"]
    prompt = m.get_recognition_prompt(
        screen_words=["齋藤", "https://evil.example", "user@example.com", "辞書語"],
        whisper_language="ja",
    )
    assert "齋藤" in prompt
    assert "辞書語" in prompt
    assert "https://" not in prompt
    assert "user@example.com" not in prompt


def test_finalize_whisper_prompt_strips_controls_and_caps_length():
    raw = "用語:齋藤。\x00\x07" + ("あ" * 500)
    out = _finalize_whisper_prompt(raw)
    assert "\x00" not in out
    assert len(out) <= 420
    assert _finalize_whisper_prompt("") == ""
    assert _finalize_whisper_prompt("  ") == ""
