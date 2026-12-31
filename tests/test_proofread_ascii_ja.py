"""設定言語ごとの句読点正規化（, . と CJK 句読点の寄せ）。"""
from core.proofreader import (
    _ascii_commas_periods_to_japanese,
    _ja_normalize_question_ending,
    _ja_reflow_instruct_punctuation,
    _ko_normalize_question_ending,
    _normalize_commas_periods_for_lang,
    _western_normalize_question_ending,
    _zh_normalize_question_ending,
)


def test_ascii_comma_between_japanese():
    assert _ascii_commas_periods_to_japanese("今日は,いい天気", "ja") == "今日は、いい天気"


def test_ascii_period_between_japanese():
    assert _ascii_commas_periods_to_japanese("終わり.次へ", "ja") == "終わり。次へ"


def test_decimal_period_preserved():
    assert _ascii_commas_periods_to_japanese("比率は3.14です", "ja") == "比率は3.14です"


def test_non_ja_unchanged():
    assert _ascii_commas_periods_to_japanese("Hello, world.", "en") == "Hello, world."


def test_zh_ascii_comma_period_to_fullwidth():
    assert _normalize_commas_periods_for_lang("你好,世界.", "zh") == "你好，世界。"


def test_zh_ideographic_comma_unified():
    assert _normalize_commas_periods_for_lang("你好、世界", "zh") == "你好，世界"


def test_ko_cjk_punct_to_halfwidth():
    assert _normalize_commas_periods_for_lang("안녕하세요、세계。", "ko") == "안녕하세요,세계."


def test_en_cjk_comma_period_to_ascii():
    assert _normalize_commas_periods_for_lang("Hello、world。", "en") == "Hello,world."


def test_de_cjk_to_ascii():
    assert _normalize_commas_periods_for_lang("Hallo、Welt。", "de") == "Hallo,Welt."


def test_ru_cjk_to_ascii():
    assert _normalize_commas_periods_for_lang("Привет、мир。", "ru") == "Привет,мир."


def test_zh_question_maru_after_ma():
    assert _zh_normalize_question_ending("你好吗。") == "你好吗？"
    assert _zh_normalize_question_ending("你好吗.") == "你好吗？"


def test_zh_question_append_when_missing():
    assert _zh_normalize_question_ending("可以吗") == "可以吗？"


def test_ko_question_period_after_yo():
    assert _ko_normalize_question_ending("갈까요.") == "갈까요?"
    assert _ko_normalize_question_ending("갈까요。") == "갈까요?"


def test_en_question_period_to_mark():
    assert _western_normalize_question_ending("Is it true.", "en") == "Is it true?"
    assert _western_normalize_question_ending("What time is it.", "en") == "What time is it?"


def test_en_western_collapses_question_period():
    assert _western_normalize_question_ending("Really?.", "en") == "Really?"


def test_ru_li_period_to_question():
    assert _western_normalize_question_ending("есть ли.", "ru") == "есть ли?"


def test_ja_reflow_instruct_merges_fragment_periods():
    s = "顔への直接噴射。粘膜への使用は避け。除毛直後の肌には使わないでください。"
    assert _ja_reflow_instruct_punctuation(s) == (
        "顔への直接噴射、粘膜への使用は避け、除毛直後の肌には使わないでください。"
    )


def test_ja_reflow_keeps_independent_imperatives():
    s = "まず電源を入れてください。次にリセットボタンを押してください。"
    assert _ja_reflow_instruct_punctuation(s) == s


def test_ja_normalize_question_strips_period_after_qmark():
    assert _ja_normalize_question_ending(
        "\u672c\u5f53\u3067\u3059\u304b?\u3002",
    ) == "\u672c\u5f53\u3067\u3059\u304b\uff1f"
    assert _ja_normalize_question_ending(
        "\u3069\u3046\u3067\u3059\u304b\uff1f\u3002",
    ) == "\u3069\u3046\u3067\u3059\u304b\uff1f"


def test_ja_normalize_question_maru_after_desuka_becomes_qmark():
    """ASR が「ですか。」だけ付けると、句点正規化＋_fix_ending で ? が消えていたのを防ぐ。"""
    assert _ja_normalize_question_ending("本当ですか。") == "本当ですか？"
    assert _ja_normalize_question_ending("本当ですか.") == "本当ですか？"


def test_ja_normalize_question_appends_qmark_when_missing():
    assert _ja_normalize_question_ending("本当ですか") == "本当ですか？"
    assert _ja_normalize_question_ending("行きますか") == "行きますか？"


def test_ja_normalize_question_keeps_existing_qmark():
    s = "明日の会議で使うファイル名は、この連番表でよいですか？"
    assert _ja_normalize_question_ending(s) == s


def test_ja_normalize_ascii_qmark_after_cjk():
    assert _ja_normalize_question_ending("\u672c\u5f53?") == "\u672c\u5f53\uff1f"


def test_ja_normalize_preserves_interrobang_style():
    assert _ja_normalize_question_ending("\u3048?!") == "\u3048?!"


def test_ja_common_punctuation_plan_cases():
    from core.proofreader import format_ja_common, text_proofreader

    assert text_proofreader.polish_local_only("東京都内で。") == "東京都内で"
    assert text_proofreader.polish_local_only("作業を続けて、") == "作業を続けて"
    assert text_proofreader.polish_local_only("確認してください") == "確認してください。"
    assert text_proofreader.polish_local_only("はい、,次へ") == "はい、次へ"
    assert text_proofreader.polish_local_only("どこですか?。") == "どこですか？"
    once = format_ja_common("はい、,次へ")
    assert format_ja_common(once) == once
    assert "3.14" in text_proofreader.polish_local_only("比率は3.14です")
    assert "300m" in text_proofreader.polish_local_only("ここから300mです")
    assert "v1.1.1" in text_proofreader.polish_local_only("版はv1.1.1です")
    assert "Node.js" in text_proofreader.polish_local_only("Node.jsを使う")
    assert "https://example.com/a" in text_proofreader.polish_local_only(
        "詳細はhttps://example.com/aを見て"
    )
    from core.proofreader import format_ja_live_segment

    assert format_ja_live_segment("今日はいい天気です") == "今日はいい天気です"
    assert format_ja_live_segment("はい、,次へ") == "はい、次へ"
    assert text_proofreader.polish_local_only("abc@def.com。") == "abc@def.com"
    assert text_proofreader.polish_local_only("Abc@Def.com") == "abc@def.com"
    assert (
        text_proofreader.polish_local_only("確認はabc@def.comに送ってください")
        == "確認はabc@def.comに送ってください。"
    )
