"""ライブ逐次注入の接続部重複除去。"""
from core.live_interval_inject import strip_repeated_live_prefix


def test_sentence_tail_repeated_at_next_head_is_removed():
    prev = "本日は会議の内容を整理します。"
    incoming = "会議の内容を整理します。まず前回の決定事項を確認します。"
    assert strip_repeated_live_prefix(prev, incoming) == "まず前回の決定事項を確認します。"


def test_phrase_overlap_without_sentence_end_on_previous():
    prev = "担当と期限をはっきりさせて"
    incoming = "担当と期限をはっきりさせて、関係者へ共有してください。"
    assert (
        strip_repeated_live_prefix(prev, incoming)
        == "関係者へ共有してください。"
    )


def test_punctuation_and_space_differences_still_deduped():
    prev = "資料を前日までに送付します"
    incoming = "資料を前日までに送付します。 質問があれば知らせてください。"
    assert (
        strip_repeated_live_prefix(prev, incoming)
        == "質問があれば知らせてください。"
    )
    prev2 = "確認します。"
    incoming2 = "確認します、次の作業に移ります。"
    assert strip_repeated_live_prefix(prev2, incoming2) == "次の作業に移ります。"


def test_non_overlapping_join_is_unchanged():
    prev = "本日は会議の内容を整理します。"
    incoming = "まず前回の決定事項を確認します。"
    assert strip_repeated_live_prefix(prev, incoming) == incoming


def test_short_particle_overlap_is_not_stripped():
    assert strip_repeated_live_prefix("今日は", "はい、そうです。") == "はい、そうです。"
    assert strip_repeated_live_prefix("資料の確認", "のちほど送ります。") == "のちほど送ります。"
    assert strip_repeated_live_prefix("これを", "を持ってきてください。") == "を持ってきてください。"


def test_fully_already_emitted_resend_becomes_empty():
    prev = "本日は会議の内容を整理します。まず前回の決定事項を確認します。"
    incoming = "まず前回の決定事項を確認します。"
    assert strip_repeated_live_prefix(prev, incoming) == ""
    assert strip_repeated_live_prefix(prev, prev) == ""


def test_full_previous_window_resent_keeps_only_new_tail():
    prev = "本日は会議の内容を整理します。まず前回の決定事項を確認します。"
    incoming = "本日は会議の内容を整理します。まず前回の決定事項を確認します。担当を決めます。"
    assert strip_repeated_live_prefix(prev, incoming) == "担当を決めます。"
