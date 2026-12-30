"""辞書 apply: カタカナ化された英字語・誤転写の補正。"""
import pytest

from core.dictionary import (
    DictionaryManager,
    _get_kakasi,
    _latin_word_to_katakana_variants,
)


def test_katakana_variants_for_owasoft():
    v = _latin_word_to_katakana_variants("owasoft")
    assert "オワソフト" in v
    assert len(v) >= 1


def test_katakana_variants_for_aqua_voice_phrase():
    v = _latin_word_to_katakana_variants("Aqua Voice")
    assert "アクアボイス" in v
    assert "アクア・ボイス" in v


def test_katakana_variants_for_aquavoice_camelcase():
    v = _latin_word_to_katakana_variants("AquaVoice")
    assert "アクアボイス" in v
    assert "アクア・ボイス" in v


def test_katakana_variants_whisper_flow():
    v = _latin_word_to_katakana_variants("Whisper Flow")
    assert "ウィスパーフロー" in v


def test_katakana_variants_claude_code_includes_asr_shapes():
    v = _latin_word_to_katakana_variants("Claude Code")
    assert "クロードコード" in v
    assert "クラウドコード" in v


def test_apply_restores_claude_code_from_katakana():
    m = DictionaryManager()
    m.recognition_words = ["Claude Code"]
    m.phrase_replacements = {}
    assert m.apply("今日はクロードコードを使う") == "今日はClaude Codeを使う"
    assert m.apply("今日はクラウドコードを使う") == "今日はClaude Codeを使う"


def test_apply_restores_aqua_voice_from_katakana():
    m = DictionaryManager()
    m.recognition_words = ["Aqua Voice"]
    m.phrase_replacements = {}
    assert m.apply("アクアボイスとウィスパーフローの違い") == "Aqua Voiceとウィスパーフローの違い"


def test_apply_restores_aquavoice_camel_from_katakana():
    m = DictionaryManager()
    m.recognition_words = ["AquaVoice"]
    m.phrase_replacements = {}
    assert m.apply("アクアボイスとウィスパーフローの違い") == "AquaVoiceとウィスパーフローの違い"


def test_apply_restores_owasoft_from_katakana():
    m = DictionaryManager()
    m.recognition_words = ["owasoft"]
    m.phrase_replacements = {}
    assert m.apply("今日はオワソフトについて") == "今日はowasoftについて"


def test_apply_restores_owasoft_alternate_katakana():
    m = DictionaryManager()
    m.recognition_words = ["owasoft"]
    v = _latin_word_to_katakana_variants("owasoft")
    assert v
    sample = f"説明{v[0]}です"
    assert "owasoft" in m.apply(sample)


def test_phrase_replacements_custom():
    m = DictionaryManager()
    m.recognition_words = []
    m.phrase_replacements = {"誤り表記": "正しい表記"}
    assert m.apply("これは誤り表記です") == "これは正しい表記です"


@pytest.mark.skipif(_get_kakasi() is None, reason="pykakasi not installed")
def test_apply_reading_unify_ja_frostbite_alternatives():
    """同読み（pykakasi）の誤表記を、認識登録の1表記に寄せる（凍傷/糖症 等、語固定ではない）。"""
    m = DictionaryManager()
    m.recognition_words = ["凍傷"]
    m.phrase_replacements = {}
    assert m.apply("顔面の糖症の処置") == "顔面の凍傷の処置"


@pytest.mark.skipif(_get_kakasi() is None, reason="pykakasi not installed")
def test_apply_reading_unify_katakana_to_registered_kanji():
    m = DictionaryManager()
    m.recognition_words = ["凍傷"]
    m.phrase_replacements = {}
    o = m.apply("軽度の\u30c8\u30a6\u30b7\u30e7\u30a6のケース")
    assert o == "軽度の凍傷のケース"


@pytest.mark.skipif(_get_kakasi() is None, reason="pykakasi not installed")
def test_apply_reading_unify_skips_when_ambiguous_reading_in_dict():
    """同じ読みの登録語が複数なら、読み照合の自動置換をしない（誤置換防止）。"""
    m = DictionaryManager()
    m.recognition_words = ["凍傷", "闘将"]
    m.phrase_replacements = {}
    out = m.apply("顔面の糖症")
    assert out == "顔面の糖症"


@pytest.mark.skipif(_get_kakasi() is None, reason="pykakasi not installed")
def test_apply_reading_unify_does_not_replace_single_kanji_in_compound():
    """1文字漢字の多義読みに引っ張られて複合語を壊さない（辞書→辞火気 の回避）。"""
    m = DictionaryManager()
    m.recognition_words = ["火気"]
    m.phrase_replacements = {}
    assert m.apply("辞書") == "辞書"


@pytest.mark.skipif(_get_kakasi() is None, reason="pykakasi not installed")
def test_apply_reading_unify_does_not_break_other_compounds_with_single_kanji_tail():
    """単漢字置換が複合語末尾へ波及しないこと（読書/蔵書/白書の安全確認）。"""
    m = DictionaryManager()
    m.recognition_words = ["火気"]
    m.phrase_replacements = {}
    assert m.apply("読書メモ") == "読書メモ"
    assert m.apply("蔵書整理") == "蔵書整理"
    assert m.apply("白書改訂") == "白書改訂"


@pytest.mark.skipif(_get_kakasi() is None, reason="pykakasi not installed")
def test_apply_reading_unify_keeps_two_plus_char_unify_behavior():
    """2文字以上セグメントの読み統一は従来どおり機能する。"""
    m = DictionaryManager()
    m.recognition_words = ["火気"]
    m.phrase_replacements = {}
    assert m.apply("化気厳禁") == "火気厳禁"


def test_apply_strips_only_prompt_adjacent_dict_echo():
    m = DictionaryManager()
    m.recognition_words = ["PySide6", "Blazor"]
    m.phrase_replacements = {}
    assert m.apply("PySide6、Blazor。") == "PySide6"
    m.recognition_words = ["A", "B", "C"]
    assert m.apply("A、B、C。") == "A"


def test_apply_standalone_slash_utterance_becomes_single_slash():
    from core.dictionary import spoken_slash_symbol

    m = DictionaryManager()
    for src in ("すらっしゅ", "スラッシュ", "スラッシュ。", "すらっしゅ。", "／", "/", "slash", "Slash"):
        assert spoken_slash_symbol(src) == "/"
        assert m.apply(src) == "/"
    assert spoken_slash_symbol("//") is None
    assert m.apply("//") == "//"
    assert m.apply("スラッシュで区切る") == "スラッシュで区切る"
    assert m.apply("パス/ファイル") == "パス/ファイル"


def test_apply_keeps_nonadjacent_dict_list_or_sentence():
    m = DictionaryManager()
    m.recognition_words = ["PySide6", "Blazor"]
    m.phrase_replacements = {}
    assert m.apply("Blazor、PySide6。") == "Blazor、PySide6。"
    m.recognition_words = ["A", "B", "C"]
    assert m.apply("A、C。") == "A、C。"
    assert m.apply("Aを使い、B。") == "Aを使い、B。"


