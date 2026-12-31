"""日本語: 動詞のて形終わりに「。」を付与（名詞のみの短文は除外）。"""
from unittest.mock import MagicMock, patch

from core.proofreader import (
    TextProofreader,
    _ja_skip_period_after_te,
    _maybe_close_ja_te_de_period,
)


def test_maybe_close_adds_period_after_te_verb():
    assert _maybe_close_ja_te_de_period("確認して") == "確認して。"
    assert _maybe_close_ja_te_de_period("読んで") == "読んで。"
    assert _maybe_close_ja_te_de_period("やって") == "やって。"


def test_maybe_close_idempotent_when_already_closed():
    assert _maybe_close_ja_te_de_period("確認して。") == "確認して。"
    assert _maybe_close_ja_te_de_period("読んで。") == "読んで。"


def test_single_kanji_plus_te_gets_period():
    assert _maybe_close_ja_te_de_period("見て") == "見て。"
    assert _maybe_close_ja_te_de_period("来て") == "来て。"


def test_noun_like_compound_de_skipped():
    assert _ja_skip_period_after_te("会議で") is True
    assert _maybe_close_ja_te_de_period("会議で") == "会議で"


def test_fix_ending_integration():
    assert TextProofreader._fix_ending("資料を送って") == "資料を送って。"


def test_fix_ending_does_not_append_period_after_question_with_comma():
    """中に「、」があると has_comma 経路に入るが、疑問形で閉じていれば「。」を足さない。"""
    s = "明日の会議で使うファイル名は、この連番表でよいですか？"
    assert TextProofreader._fix_ending(s) == s
    s2 = "A、B?"
    assert TextProofreader._fix_ending(s2) == s2


def test_te_comma_at_end_drops_open_comma():
    """終端の「て、」は未完の接続として読点だけ落とし、自動句点は付けない。"""
    assert TextProofreader._fix_ending(
        "明日までに資料を確認して、",
    ) == "明日までに資料を確認して"
    assert TextProofreader._fix_ending("急いで送って、") == "急いで送って"
    assert TextProofreader._fix_ending("読んで、") == "読んで"
    assert TextProofreader._fix_ending("作業を続けて、") == "作業を続けて"


def test_te_comma_halfwidth_comma():
    assert TextProofreader._fix_ending("確認して,") == "確認して"


def test_proofread_short_te_utterance():
    mock_settings = MagicMock()
    mock_settings.get = MagicMock(return_value="ja")
    with patch("core.proofreader.settings_manager", mock_settings):
        with patch.object(TextProofreader, "_fix_with_ai", lambda self, t, lang: t):
            p = TextProofreader()
            assert p.polish_local_only("見て") == "見て。"
