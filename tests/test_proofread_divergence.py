"""proofread_too_divergent_from_transcript / proofread_looks_like_assistant_refusal の挙動。"""
from core.proofreader import (
    proofread_looks_like_assistant_refusal,
    proofread_too_divergent_from_transcript,
)


def test_similar_utterance_not_divergent():
    raw = "EA開発において重要なことは何ですか"
    fixed = "EA開発において重要なことは何ですか。"
    assert proofread_too_divergent_from_transcript(raw, fixed) is False


def test_long_answer_to_question_is_divergent():
    raw = "EA開発において重要なことは何ですか"
    essay = (
        "ビジネスニーズと技術的要件の整合性を保つことです。これにより、システムが実際の業務に適合し、"
        "効果的に機能することが確保されます。"
    )
    assert proofread_too_divergent_from_transcript(raw, essay) is True


def test_minor_punctuation_not_divergent():
    assert proofread_too_divergent_from_transcript("今日はいい天気", "今日は、いい天気。") is False


def test_refusal_template_discarded():
    raw = "魅力的な宣伝文にしてほしい"
    refusal = "申し訳ありませんが、そのリクエストにはお応えできません。"
    assert proofread_looks_like_assistant_refusal(raw, refusal) is True


def test_user_actually_apologizing_not_refusal():
    raw = "申し訳ありません、遅れました"
    proof = "申し訳ありません、遅れました。"
    assert proofread_looks_like_assistant_refusal(raw, proof) is False
