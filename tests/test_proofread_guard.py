"""転写に対する校正の幻覚挿入ガード（proofread_adds_ungrounded_insertions）。"""

from core.proofreader import proofread_adds_ungrounded_insertions


def test_detects_llm_style_clause_insertion():
    raw = (
        "お客様の法律上の権利を制限するものではありませんので、"
        "保証期間経過後の修理についてご不明の場合は、"
        "お買い上げの販売店または当社お客様相談室へお問い合わせください。"
    )
    proof = (
        "お客様の法律上の権利を制限するものではありませんので、おすすめです。"
        "保証期間経過後の修理についてご不明の場合は、"
        "お買い上げの販売店または当社お客様相談室へお問い合わせください。"
    )
    assert proofread_adds_ungrounded_insertions(raw, proof) is True


def test_allows_punctuation_only_insert():
    raw = "こんにちは世界"
    proof = "こんにちは世界。"
    assert proofread_adds_ungrounded_insertions(raw, proof) is False


def test_allows_homophone_style_replace_not_pure_insert():
    raw = "There house is red."
    proof = "Their house is red."
    assert proofread_adds_ungrounded_insertions(raw, proof) is False


def test_identical_is_false():
    s = "同一の文です。"
    assert proofread_adds_ungrounded_insertions(s, s) is False
