from core.word_count import count_words


def test_count_words_latin():
    assert count_words("hello world") == 2
    assert count_words("  foo   bar  ") == 2


def test_japanese_uses_morphemes_not_kanakana_chars():
    # TinySegmenter: こんにちは → 3 語（1字1語ではない）
    assert count_words("こんにちは", language="ja") == 3
    assert count_words("東京大学", language="ja") == 2


def test_chinese_uses_jieba_words():
    assert count_words("你好世界", language="zh") == 2


def test_korean_whitespace_words():
    assert count_words("안녕 하세요", language="ko") == 2


def test_mixed_latin_with_language_ja_uses_latin_when_mostly_ascii():
    assert count_words("hello world", language="ja") == 2


def test_mixed_latin_japanese():
    n = count_words("hello東京", language="ja")
    assert n >= 2
