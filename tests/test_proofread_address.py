"""住所の不要な読点・句点除去。一般文は壊さない。"""
from core.proofreader import (
    _cleanup_ja_address_punctuation,
    text_proofreader,
)


def test_owner_address_strips_comma_and_period():
    src = "千葉県市原市、五井中央西1－6－23．"
    assert text_proofreader.polish_local_only(src) == "千葉県市原市五井中央西1-6-23"
    assert text_proofreader.apply_post_pipeline(src) == "千葉県市原市五井中央西1-6-23"


def test_address_ascii_period_and_comma():
    src = "千葉県市原市、五井中央西1-6-23."
    assert text_proofreader.polish_local_only(src) == "千葉県市原市五井中央西1-6-23"


def test_address_commas_between_admin_units_and_number():
    src = "千葉県、市原市、五井中央西、1-6-23"
    assert _cleanup_ja_address_punctuation(src) == "千葉県市原市五井中央西1-6-23"
    assert text_proofreader.polish_local_only(src) == "千葉県市原市五井中央西1-6-23"


def test_plain_address_without_punct_unchanged():
    src = "東京都渋谷区神宮前1-2-3"
    assert text_proofreader.polish_local_only(src) == src


def test_general_sentence_keeps_comma_and_period():
    assert text_proofreader.polish_local_only("今日はいい天気です") == "今日はいい天気です。"
    assert text_proofreader.polish_local_only("今日は、いい天気です。") == "今日は、いい天気です。"


def test_sentence_with_address_keeps_sentence_period():
    src = "住所は千葉県市原市、五井中央西1-6-23です。"
    out = text_proofreader.polish_local_only(src)
    assert out.endswith("です。")
    assert "市原市五井" in out
    assert "、" not in out.split("です")[0]


def test_two_prefectures_keep_list_comma():
    src = "東京都、大阪府の制度を比べます。"
    assert "東京都、大阪府" in text_proofreader.polish_local_only(src)


def test_address_and_number_survive_common_format():
    src = "住所は千葉県市原市五井中央西1-6-23です"
    out = text_proofreader.polish_local_only(src)
    assert "1-6-23" in out
    assert out.endswith("です。")
