"""
コマンドルーター

音声入力テキストからコマンドキーワードを検出し、
テキストとコマンドアクションに分離する。

キーワード→キー名のマッピングは settings.json の special_commands から
動的にロードされるため、ユーザーが任意の言語で自由に設定できる。
"""
import re
from typing import List, Dict, Any

from core.settings import settings_manager

# サポートするキー操作の一覧 (send_key() が処理できるもの)
AVAILABLE_KEYS = [
    'enter', 'tab', 'backspace', 'space', 'delete', 'escape',
    'up', 'down', 'left', 'right', 'home', 'end',
]

# STT / 校正で付く前後の区切り（キーワードに隣接するものだけ除去）
PUNCTUATION_BEFORE = '、，,'
# 文末に付きやすい句読点（英日・全角含む）
PUNCTUATION_AFTER = '、。.,;:!?！？．，'


def _build_command_map() -> Dict[str, str]:
    """settings から keyword→key_name マッピングを構築する。"""
    cmd_map: Dict[str, str] = {}
    special = settings_manager.get('special_commands', {})
    for key_name, keywords in special.items():
        if not isinstance(keywords, list):
            continue
        for kw in keywords:
            kw_stripped = kw.strip()
            if kw_stripped:
                cmd_map[kw_stripped] = key_name
    return cmd_map


def _text_contains_keyword_ci(text: str, keywords: list[str]) -> bool:
    """トリガー語が部分一致するか（大文字・小文字を区別しない）。"""
    folded = text.casefold()
    return any(kw.casefold() in folded for kw in keywords)


def _canonicalize_keywords_ci(text: str, sorted_keywords: list[str]) -> str:
    """長い語から順に、トリガー語の大文字小文字を settings の表記へ揃える。"""
    result = text
    for kw in sorted_keywords:
        result = re.sub(re.escape(kw), kw, result, flags=re.IGNORECASE)
    return result


def remove_punctuation_around_command(text: str, keywords: list[str]) -> str:
    """コマンドキーワード直前直後の句読点を除去する（キーワードに隣接する範囲のみ）。"""
    result = text
    for keyword in keywords:
        pattern = (
            f'([{re.escape(PUNCTUATION_BEFORE)}])*'
            f'{re.escape(keyword)}'
            f'([{re.escape(PUNCTUATION_AFTER)}])*'
        )
        result = re.sub(pattern, keyword, result)
    return result


def _is_substantial_text_segment(content: str) -> bool:
    """注入すべき文字があるか（空白・句読点のみは False）。"""
    if not content or not content.strip():
        return False
    rest = re.sub(
        r'[\s\u00a0\u3000.,;:!?、。．，！？）」』]+',
        '',
        content,
    )
    return len(rest) > 0


def _router_has_text_content(actions: List[Dict[str, Any]]) -> bool:
    """コマンド以外に注入対象となるテキストがあるか。"""
    for a in actions:
        if a.get('type') == 'text' and _is_substantial_text_segment(a.get('content', '')):
            return True
    return False


def _drop_insubstantial_text_actions(actions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """「 .」のようなゴミ断片を除く（キー送信のみの発話向け）。"""
    out: List[Dict[str, Any]] = []
    for a in actions:
        if a.get('type') == 'text' and not _is_substantial_text_segment(a.get('content', '')):
            continue
        out.append(a)
    return out


# re.split ではキーワード両側の空白が隣のテキストに残り、コマンド直後にスペースが注入される
_WS_AROUND_COMMANDS = ' \t\u3000\u00a0'


def _trim_spaces_adjacent_to_commands(actions: List[Dict[str, Any]]) -> None:
    """コマンド境界のスペース・タブ（全角空白含む）を除去。改行は保持。"""
    n = len(actions)
    for i, a in enumerate(actions):
        if a.get('type') != 'text':
            continue
        c = a.get('content', '')
        if i > 0 and actions[i - 1].get('type') == 'command':
            c = c.lstrip(_WS_AROUND_COMMANDS)
        if i < n - 1 and actions[i + 1].get('type') == 'command':
            c = c.rstrip(_WS_AROUND_COMMANDS)
        a['content'] = c


def _rstrip_sentence_punctuation(s: str) -> str:
    """Special commands のみの発話向けに文末の句読点・閉じ括弧類を落とす。"""
    end_chars = ' \t\u00a0\u3000.,;:!?、。．，！？）」』'
    t = s
    while t and t[-1] in end_chars:
        t = t[:-1]
    return t


def process_router(text: str) -> tuple[List[Dict[str, Any]], str]:
    """テキストを解析してコマンドキーワードを検出し、アクションリストに変換する。

    Returns:
        (アクションのリスト, ルーター正規化後の全文)
        正規化後の全文は履歴・フォールバック表示用（コマンドのみ発話時は文末句読点を除去）。
    """
    if not text:
        return [], ''

    command_map = _build_command_map()
    if not command_map:
        return [{'type': 'text', 'content': text}], text

    keywords = list(command_map.keys())

    if not _text_contains_keyword_ci(text, keywords):
        return [{'type': 'text', 'content': text}], text

    # 長いキーワードから先に正規化（短い語が長い語の一部にマッチするのを防ぐ）
    sorted_keywords = sorted(keywords, key=len, reverse=True)
    text = _canonicalize_keywords_ci(text, sorted_keywords)
    text = remove_punctuation_around_command(text, keywords)
    pattern = '(' + '|'.join(re.escape(kw) for kw in sorted_keywords) + ')'

    parts = re.split(pattern, text)

    result: List[Dict[str, Any]] = []
    for part in parts:
        if not part:
            continue
        if part in command_map:
            result.append({'type': 'command', 'key': command_map[part]})
        else:
            result.append({'type': 'text', 'content': part})

    _trim_spaces_adjacent_to_commands(result)
    result = _drop_insubstantial_text_actions(result)

    if not _router_has_text_content(result):
        text = _rstrip_sentence_punctuation(text)

    return result, text
