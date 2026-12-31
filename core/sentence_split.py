"""
転写後テキストの文境界（句読点ベース）。

音声のチャンク分割とは独立。句読点に沿って文単位に分け、必要なら改行でつなぐ。

ライブ間隔注入では「一文遅れ」: 今回の転写で最新と判断した文末は出さず、
その一つ前の文末までを出す（言語非依存。次回以降に続きと結合して音声に追従させる）。
"""
from __future__ import annotations

import re

# ASR が中間に入れがちな「…ぐらい。」を文頭にしない（ライブ区切り・文分割の両方で使用）
_FALSE_EXTENT_BEFORE_PERIOD = (
    "ぐらい",
    "くらい",
    "ほど",
    "前後",
    "あたり",
    "程度",
)


def _is_false_extent_ja_period_boundary(text: str, period_index: int) -> bool:
    """数量・距離のあとに付いた誤検出っぽい 。／． を文境界として扱わない。"""
    if period_index <= 0:
        return False
    ch = text[period_index]
    if ch not in "。．":
        return False
    before = text[:period_index].rstrip()
    if not before:
        return False
    return any(before.endswith(s) for s in _FALSE_EXTENT_BEFORE_PERIOD)


_PROTECTED_DOT_RE = re.compile(
    r'https?://[A-Za-z0-9._~:/?#\[\]@!$&\'()*+,;=%\-]+'
    r'|[A-Za-z]+\.[A-Za-z][A-Za-z0-9.]*'
    r'|[A-Za-z]*\d+(?:\.\d+)+'
    r'|\d+\.\d+'
)


def _dot_inside_protected_span(text: str, index: int) -> bool:
    if index < 0 or index >= len(text) or text[index] not in '.．。':
        return False
    from core.spoken_literals import index_inside_literal_span

    if index_inside_literal_span(text, index):
        return True
    if text[index] != '.':
        return False
    for m in _PROTECTED_DOT_RE.finditer(text):
        if m.start() <= index < m.end() and '.' in m.group(0):
            return True
    return False


def _skip_auxiliary_period(text: str, i: int) -> bool:
    """位置 i の句点が文境界に不適切か（数量のあとの誤句点など）。"""
    if _dot_inside_protected_span(text, i):
        return True
    return _is_false_extent_ja_period_boundary(text, i)


def split_sentences(text: str) -> list[str]:
    """句読点で文に分割する（日本語の。．！？、英語の . ! ? … など）。

    数字中の小数点（3.14）は文境界にしない。
    """
    t = (text or "").strip()
    if not t:
        return []

    sentences: list[str] = []
    start = 0
    n = len(t)
    i = 0

    while i < n:
        if t[i] in "。．！？!?…":
            if t[i] in "。．" and _dot_inside_protected_span(t, i):
                i += 1
                continue
            if _skip_auxiliary_period(t, i):
                i += 1
                continue
            i += 1
            j = i
            while j < n and t[j] in " \t\n\r　":
                j += 1
            sentences.append(t[start:j].strip())
            start = j
            i = j
            continue

        if t[i] == "." and (i == 0 or not t[i - 1].isdigit()) and not _dot_inside_protected_span(t, i):
            j = i + 1
            if j >= n:
                sentences.append(t[start:j].strip())
                start = j
                i = j
                continue
            if t[j] in " \t\n":
                while j < n and t[j] in " \t\n":
                    j += 1
                if j >= n or t[j].isupper() or ("\u4e00" <= t[j] <= "\u9fff"):
                    sentences.append(t[start:j].strip())
                    start = j
                    i = j
                    continue

        i += 1

    if start < n:
        sentences.append(t[start:n].strip())
    return [p for p in sentences if p]


def looks_like_terminal_sentence_punct(s: str) -> bool:
    """文末として扱える句読点で終わるか（空白除く）。"""
    t = (s or "").strip()
    if len(t) < 1:
        return False
    ch = t[-1]
    if ch in "。．.!?！？":  # U+002E と全角句点の両方（英語・日本語）
        return True
    if ch in "…":
        return False
    if t.endswith("..."):
        return False
    return False


_CONTINUATION_END_EN = re.compile(
    r"\b(and|or|but|nor|the|a|an|to|of|if|because|with|for|as|so|at|in|on|by|from)\s*$",
    re.I,
)


def is_ambiguous_live_emit_segment(segment: str) -> bool:
    """ライブ注入ではこの区切りを採用しない方がよいと判断する文。

    句点は付いているが、省略・接続の続きが来そうなパターン（言語横断の軽いヒューリスティック）。
    """
    t = (segment or "").strip()
    if not t:
        return True
    if t[-1] == "\u2026" or t[-1] == "…":
        return True
    if t.endswith("..."):
        return True
    if t[-1] in ",、，":
        return True
    low = t.lower().rstrip()
    if _CONTINUATION_END_EN.search(low):
        return True
    for suf in ("、", "，", "：", "；", ":", ";"):
        if t.endswith(suf):
            return True
    return False


def end_after_k_sentence_boundaries(text: str, k: int, start_from: int = 0) -> int | None:
    """start_from から数えて k 個目の文末直後（exclusive）。足りなければ None。"""
    if k <= 0:
        return start_from
    pos = start_from
    for _ in range(k):
        nxt = next_sentence_end_exclusive(text, pos)
        if nxt is None:
            return None
        pos = nxt
    return pos


def iter_sentence_end_exclusives(text: str) -> list[int]:
    """全文から順に文末 exclusive インデックスを列挙。"""
    out: list[int] = []
    pos = 0
    while True:
        nxt = next_sentence_end_exclusive(text, pos)
        if nxt is None:
            break
        out.append(nxt)
        pos = nxt
    return out


def _collect_confident_sentence_cuts(text: str, min_char: int) -> list[int]:
    """min_char より後ろで始まる「信頼できる」文末の exclusive 位置（昇順）。"""
    boundaries = iter_sentence_end_exclusives(text)
    prev = 0
    out: list[int] = []
    for cut in boundaries:
        seg = text[prev:cut].strip()
        if (
            cut > min_char
            and looks_like_terminal_sentence_punct(seg)
            and not is_ambiguous_live_emit_segment(seg)
        ):
            out.append(cut)
        prev = cut
    return out


def live_injection_lagged_emit_cut_exclusive(
    text: str,
    min_char: int,
    *,
    allow_single_sentence_flush: bool = False,
) -> int | None:
    """ライブ注入: 「今回文末と判断した文」は出さず、その一つ前の文末まで（exclusive）。

    言語に依存しない。確定には最低 2 つの文末候補が必要（最新は次回に回す）。
    allow_single_sentence_flush: バッファ上限時など、文末が 1 つしかないときだけその位置で吐き出す。
    """
    valid_cuts = _collect_confident_sentence_cuts(text, min_char)
    if len(valid_cuts) >= 2:
        return valid_cuts[-2]
    if allow_single_sentence_flush and len(valid_cuts) == 1:
        return valid_cuts[0]
    return None


def max_window_safe_prefix_exclusive(text: str, min_char: int) -> int | None:
    """バッファ上限時: 末尾が未完に見えるとき、確実に完結している文だけをまとめて返す exclusive 終端。"""
    parts = split_sentences(text)
    if len(parts) < 2:
        return None
    last = parts[-1].strip()
    if looks_like_terminal_sentence_punct(last) and not is_ambiguous_live_emit_segment(last):
        cut = end_after_k_sentence_boundaries(text, len(parts), 0)
        if cut is not None and cut > min_char:
            return cut
        return None
    n_complete = len(parts) - 1
    cut = end_after_k_sentence_boundaries(text, n_complete, 0)
    if cut is None:
        return None
    if cut <= min_char:
        return None
    return cut


def choose_live_injection_emit_cut(
    text: str,
    min_char: int,
    *,
    at_max_window: bool,
) -> int | None:
    """ライブ間隔注入用: 転写してよい exclusive 終端。無ければ None（待つ）。

    通常: 文末を 1 つ手前まで（最新の完結文は次の間隔に回す）。言語非依存。
    at_max_window: 文末が 1 つしかないときだけその位置でフラッシュ。その後もダメなら従来の安全接頭辞／弱い区切り。
    """
    cut = live_injection_lagged_emit_cut_exclusive(
        text, min_char, allow_single_sentence_flush=False,
    )
    if cut is not None:
        return cut
    if at_max_window:
        cut = live_injection_lagged_emit_cut_exclusive(
            text, min_char, allow_single_sentence_flush=True,
        )
        if cut is not None:
            return cut
        cut = max_window_safe_prefix_exclusive(text, min_char)
        if cut is not None:
            return cut
        weak = next_sentence_end_exclusive(text, min_char)
        if weak is not None:
            return weak
    return None


def next_sentence_end_exclusive(text: str, start_from: int = 0) -> int | None:
    """text 内で start_from 以降に現れる最初の文末の直後（exclusive インデックス）。

    見つからなければ None。
    """
    t = text or ""
    n = len(t)
    i = max(0, min(int(start_from), n))
    while i < n:
        if t[i] in "。．！？!?…":
            if t[i] in "。．" and _dot_inside_protected_span(t, i):
                i += 1
                continue
            if _skip_auxiliary_period(t, i):
                i += 1
                continue
            j = i + 1
            while j < n and t[j] in " \t\n\r　":
                j += 1
            return j
        if t[i] == "." and (i == 0 or not t[i - 1].isdigit()) and not _dot_inside_protected_span(t, i):
            j = i + 1
            if j >= n:
                return j
            if t[j] in " \t\n":
                while j < n and t[j] in " \t\n":
                    j += 1
                if j >= n or t[j].isupper() or ("\u4e00" <= t[j] <= "\u9fff"):
                    return j
        i += 1
    return None
