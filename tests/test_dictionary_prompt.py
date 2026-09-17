"""辞書: 転写言語別 Whisper プロンプト。"""
from core.dictionary import (
    DictionaryManager,
    _fallback_terms_only,
    _format_whisper_dictionary_prompt,
)


def test_format_ja_zh_use_ideographic_comma():
    assert '、' in _format_whisper_dictionary_prompt(['火気', '試験'], 'ja')
    assert '术语' in _format_whisper_dictionary_prompt(['词'], 'zh')


def test_format_ko_en_de_templates():
    k = _format_whisper_dictionary_prompt(['용어'], 'ko')
    assert '용어' in k
    e = _format_whisper_dictionary_prompt(['foo', 'bar'], 'en')
    assert 'Terms:' in e
    assert 'foo' in e
    d = _format_whisper_dictionary_prompt(['Begriff'], 'de')
    assert 'Begriffe:' in d


def test_format_none_defaults_to_en():
    s = _format_whisper_dictionary_prompt(['a', 'b'], None)
    assert 'Terms:' in s
    assert 'a' in s


def test_fallback_terms_only():
    assert _fallback_terms_only(['x', 'y'], 'ja') == '用語:x。\n用語:y。'
    assert _fallback_terms_only(['a', 'b'], 'zh') == '术语：a。\n术语：b。'
    assert _fallback_terms_only(['x', 'y'], 'en') == 'x, y'


def test_get_recognition_prompt_independent_of_registration_order():
    """同一語集合なら登録順に依らず Whisper 用プロンプトが一致する。"""
    a = DictionaryManager()
    a.apply_import_dict({"recognition_words": ["zzz", "aa", "bbb"]})
    b = DictionaryManager()
    b.apply_import_dict({"recognition_words": ["bbb", "aa", "zzz"]})
    assert a.get_recognition_prompt(whisper_language="en") == b.get_recognition_prompt(
        whisper_language="en",
    )
    assert a.get_recognition_prompt(whisper_language="ja") == b.get_recognition_prompt(
        whisper_language="ja",
    )
