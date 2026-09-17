"""ASR 説明幻覚のヒューリスティック。"""
from core.transcript_hallucination import looks_like_ja_explainer_hallucination


def test_detects_comparison_explainer_template():
    s = (
        "アクアボイスとウィスパーフォローの違いは、主に機能と使用目的にあります。"
        "アクアボイスは水中での音声通信を可能にする技術で、特にダイビングや水中作業でのコミュ。"
    )
    assert looks_like_ja_explainer_hallucination(s) is True


def test_short_question_not_flagged():
    s = "アクアボイスとウィスパーフォローの違いは何ですか。"
    assert looks_like_ja_explainer_hallucination(s) is False


def test_aqua_water_confusion_pair():
    s = "アクアボイスは水中での音声通信です。"
    assert looks_like_ja_explainer_hallucination(s) is True


def test_detects_usage_and_purpose_variant():
    """主に機能と用途 / 水中環境 / 一方 のテンプレ。"""
    s = (
        "アクアボイスとイスパーフローの違いは、主に機能と用途にあります。"
        "アクアボイスは水中での音声通信を目的とした技術で、特に水中環境でのコミュニケーションに特化しています。一方。"
    )
    assert looks_like_ja_explainer_hallucination(s) is True
