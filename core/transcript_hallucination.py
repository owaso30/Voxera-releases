"""
Whisper 等の ASR が、質問に続けて「説明文」「比較解説」を捏造するケースの検出。

辞書・画面語が製品名を与えつつ、モデルが別ドメイン（例: aqua→水中通信）へ飛ぶときに
最小プロンプトで再転写するためのヒューリスティック。
"""
from __future__ import annotations

# 短い発話のあとに続く説明テンプレ（比較質問の幻覚で出やすい）
_JA_EXPLAINER_MARKERS = (
    "主に機能と使用目的",
    "主に機能と用途",
    "使用目的にあります",
    "用途にあります",
    "水中での音声通信",
    "水中での音声",
    "水中での音声通信を目的とした",
    "水中環境でのコミュニケーション",
    "ダイビングや水中",
    "技術で、特に",
    "コミュニケーションに特化しています",
)

# 「アクア」製品名と水中の意味が混線したときの典型
_JA_AQUA_WATER_CONFUSION = (
    ("アクアボイス", "水中"),
    ("アクアボイス", "ダイビング"),
    ("アクアボイス", "水中環境"),
    ("Aqua Voice", "水中"),
)


def looks_like_ja_explainer_hallucination(text: str) -> bool:
    """日本語転写が、聞き取りより説明・百科調の捏造に見えるか（ヒューリスティック）。"""
    t = (text or "").strip()
    if not t:
        return False
    for a, b in _JA_AQUA_WATER_CONFUSION:
        if a in t and b in t:
            return True
    if len(t) < 50:
        return False
    if any(m in t for m in _JA_EXPLAINER_MARKERS):
        return True
    # 冒頭が比較・疑問なのに長大な説明へ続く
    head = t[:60]
    if ("違い" in head or "違いは" in head or "ちがい" in head) and len(t) > 120:
        if (
            "主に" in t
            or "使用目的" in t
            or "用途に" in t
            or "機能と" in t
            or "特化" in t
        ):
            return True
    # 比較製品名っぽいのに百科調の「一方」で切るテンプレ
    if len(t) > 100 and ("一方。" in t or "一方、" in t) and ("特化" in t or "目的とした" in t):
        return True
    return False
