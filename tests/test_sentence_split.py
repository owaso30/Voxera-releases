from core.sentence_split import (
    choose_live_injection_emit_cut,
    live_injection_lagged_emit_cut_exclusive,
    max_window_safe_prefix_exclusive,
    next_sentence_end_exclusive,
    split_sentences,
)


def test_split_japanese_two_sentences():
    s = "今日はいい天気です。明日も晴れます。"
    parts = split_sentences(s)
    assert len(parts) == 2
    assert "天気です" in parts[0]
    assert "晴れます" in parts[1]


def test_split_preserves_decimal():
    s = "円周率は3.14です。覚えやすいです。"
    parts = split_sentences(s)
    assert any("3.14" in p for p in parts)


def test_next_sentence_end_finds_first_after_start():
    s = "短い。次の文です。"
    j = next_sentence_end_exclusive(s, 0)
    assert j is not None
    assert s[j - 1 : j] in ("。", ".")
    assert "次の文" in s[j:]


def test_next_sentence_end_skips_false_extent_period():
    """「…ぐらい。」の誤句点では区切らず、次の文末まで進む。"""
    s = "10から15センチぐらい。2つくらい離してスプレーし、続きです。"
    j0 = next_sentence_end_exclusive(s, 0)
    assert j0 is not None
    assert "ぐらい" in s[:j0] and "2つくらい" in s[:j0]
    assert s[j0 - 1] == "。"


def test_split_keeps_extent_phrase_with_false_period():
    s = "10から15センチぐらい。2つくらい離してスプレーし。"
    parts = split_sentences(s)
    assert len(parts) == 1
    assert "ぐらい" in parts[0] and "離して" in parts[0]


def test_next_sentence_end_respects_start_from():
    s = "Aです。Bです。Cです。"
    j0 = next_sentence_end_exclusive(s, 0)
    assert j0 is not None
    j1 = next_sentence_end_exclusive(s, j0)
    assert j1 is not None and j1 > j0
    j2 = next_sentence_end_exclusive(s, j1)
    assert j2 is not None and j2 > j1
    assert next_sentence_end_exclusive(s, j2) is None


def test_live_injection_waits_if_only_comma_like_no_punct():
    s = "one thing"
    assert choose_live_injection_emit_cut(s, 0, at_max_window=False) is None


def test_live_injection_single_sentence_waits_without_max():
    """文末が 1 つだけのときは遅延（最新文は次回）。max なしでは出さない。"""
    s = "Only one sentence here."
    assert live_injection_lagged_emit_cut_exclusive(s, 0) is None
    assert choose_live_injection_emit_cut(s, 0, at_max_window=False) is None


def test_live_injection_lags_one_sentence_behind_en():
    """英語: 最新の文末は出さず、その手前の文末まで。"""
    s = (
        "First sentence is short. "
        + "x" * 24
        + " Second sentence ends here. Third sentence waits."
    )
    min_c = 5
    cut = choose_live_injection_emit_cut(s, min_c, at_max_window=False)
    assert cut is not None
    assert "Second sentence" in s[:cut]
    assert "Third sentence" not in s[:cut]


def test_live_injection_lags_japanese_three_sentences():
    """日本語でも同じく、直近の文末は次回に回す。"""
    s = "一文目です。二文目の内容です。三文目はまだ。"
    min_c = 2
    cut = choose_live_injection_emit_cut(s, min_c, at_max_window=False)
    assert cut is not None
    assert "二文目" in s[:cut]
    assert "三文目" not in s[:cut]


def test_live_injection_max_window_flushes_single_sentence():
    """バッファ上限時は文末が 1 つしかなくても吐き出す（遅延不能）。"""
    s = "Single complete sentence only."
    cut = choose_live_injection_emit_cut(s, 0, at_max_window=True)
    assert cut is not None
    assert s[:cut].strip().endswith(".")


def test_max_window_safe_prefix_leaves_trailing_incomplete():
    s = "最初の文です。 " + "y" * 60 + " second runs without ending punct"
    cut = max_window_safe_prefix_exclusive(s, 3)
    assert cut is not None
    assert s[:cut].strip().endswith("。")
    assert "second runs" not in s[:cut]


def test_split_does_not_break_version_or_nodejs():
    parts = split_sentences("版はv1.1.1です。Node.jsを使います。")
    assert any("v1.1.1" in p for p in parts)
    assert any("Node.js" in p for p in parts)
    assert next_sentence_end_exclusive("Node.jsを使います。", 0) is not None
