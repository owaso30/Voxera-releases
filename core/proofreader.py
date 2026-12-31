"""転写後処理: フィラー除去・LLM 校正（server と同一システムプロンプト）・ローカル整形。"""
import difflib
import logging
import re
import unicodedata

from core.settings import settings_manager
from core.transcript_lang_match import transcript_plausible_for_language

logger = logging.getLogger(__name__)

# server/src/constants.js PROOFREAD_SYSTEM_MSG と同一（トークン節約のため簡潔に、意味は同等）
_PROOFREAD_SYSTEM_MSG = (
    '転写の誤字・句読点・漢字のみ整える。語順と内容は不変。'
    '英固有名は維持、無理なカナ化禁止。追記・要約・比較・百科・Q&A的説明は禁止。本文のみ。'
)

_PROOFREAD_SYSTEM_MSG_NON_JA = (
    'Transcript: spelling/punctuation only, same language. '
    'No additions, summaries, or answers. Body only.'
)

# LLM 応答に付与されがちなラベルを一括除去するための正規表現
_LABEL_PATTERN = re.compile(
    r'^(?:テキスト|校正した文章|校正したテキスト|処理結果|結果|校正|処理|変換'
    r'|以下が校正した文章|以下が処理結果|以下が結果):\s*',
    re.IGNORECASE | re.MULTILINE,
)

# 挿入検出時に「意味のある文字」から除く（句読点・括弧・空白のみの挿入は許容）
_INSERT_IGNORABLE_CHARS = frozenset(
    ' \t\n\r\u3000。、，．,.!?！？…:「」『』（）・—－-*/'
)


def _normalize_for_proof_guard(s: str) -> str:
    return unicodedata.normalize('NFKC', (s or '')).replace(' ', '').replace('\u3000', '')


def _significant_insert_chunk(chunk: str) -> str:
    return ''.join(c for c in chunk if c not in _INSERT_IGNORABLE_CHARS)


def proofread_adds_ungrounded_insertions(
    raw_transcript: str,
    proofread: str,
    *,
    min_significant_run: int = 4,
) -> bool:
    """校正文が転写原文にない中〜長い挿入を含むなら True（LLM の幻覚抑止用）。

    置換（同音異字など）は opcodes の replace として現れ、純粋 insert のみ検査する。
    """
    if not raw_transcript or not proofread:
        return False
    a = _normalize_for_proof_guard(raw_transcript)
    b = _normalize_for_proof_guard(proofread)
    if not a or not b or a == b:
        return False
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for tag, _i1, _i2, j1, j2 in sm.get_opcodes():
        if tag != 'insert':
            continue
        sig = _significant_insert_chunk(b[j1:j2])
        if len(sig) < min_significant_run:
            continue
        if sig not in a:
            return True
    return False


def proofread_looks_like_assistant_refusal(raw_transcript: str, proofread: str) -> bool:
    """校正文がチャットボットの拒否・謝罪の定型で、発話に無いなら True（転写のみ採用）。

    「〜してほしい」等の指示口調を、モデルが「自分への依頼」と誤解して拒否文を返すのを防ぐ。
    """
    raw = (raw_transcript or "").strip()
    proof = (proofread or "").strip()
    if not proof:
        return False
    raw_n = _normalize_for_proof_guard(raw)

    strong = (
        "そのリクエストにはお応えできません",
        "そのご要望にはお応えできません",
        "I'm sorry, but I can't",
        "I can't assist with that",
        "I cannot comply with",
        "I apologize, but I cannot",
    )
    for s in strong:
        if s in proof or s.lower() in proof.lower():
            if s not in raw and s.lower() not in raw.lower():
                return True

    if "申し訳ありません" in proof or "申し訳ございません" in proof:
        if "申し訳" not in raw and "わび" not in raw_n:
            if any(
                x in proof
                for x in (
                    "お応えできません",
                    "お応えしかね",
                    "対応できません",
                    "リクエストに",
                    "ご要望に",
                    "承ることができません",
                )
            ):
                return True
    return False


def proofread_too_divergent_from_transcript(raw_transcript: str, proofread: str) -> bool:
    """校正文が発話と別物（質問への長文回答・別トピックの文章など）なら True。転写のみ採用する。"""
    raw = (raw_transcript or "").strip()
    proof = (proofread or "").strip()
    if not raw or not proof:
        return False
    a = _normalize_for_proof_guard(raw)
    b = _normalize_for_proof_guard(proof)
    if not a or not b or a == b:
        return False
    # 短い発話に対し不自然に長い（LLM が質問に「答える」パターン）
    if len(a) >= 8 and len(b) > max(len(a) * 2, len(a) + 70):
        return True
    ratio = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
    if len(a) <= 300 and ratio < 0.34 and (len(b) > len(a) + 25 or len(b) > len(a) * 1.4):
        return True
    return False


# 日本語フィラー（\b は先頭の「ん」等で効かない場合があるが ASR では多く有効）
_FILLER_PATTERNS_JA = [
    r'\bえー\b',
    r'\bあー\b',
    r'\bまあ\b',
    r'\bその\b(?=\s)',
    r'\bえっと\b',
    r'\bあの\b(?=\s)',
    r'\bなんか\b',
    r'\bみたいな\b(?=\s)',
]

# 欧文・ラテン転写向けフィラー（適度に保守的）
_FILLER_PATTERNS_LATIN = [
    r'(?i)\bum+\b',
    r'(?i)\buh+\b',
    r'(?i)\berm\b',
    r'(?i)\bah+\b',
    r'(?i)\bhmm+\b',
    r'(?i)\buhm+\b',
    r'(?i)\bmhm\b',
]

# 中国語（簡体字転写で多い感嘆・つなぎのみ）
_FILLER_PATTERNS_ZH = [
    r'嗯+',
    r'呃+',
    r'啊+',
    r'诶+',
    r'哎+',
]

# 韓国語の短いつなぎ（文頭・空白区切り）
_FILLER_PATTERNS_KO = [
    r'^(?:어|음|그)\s+',
    r'\s+(?:어|음)\s+',
]

# 文末が述語で終わっているか判定するパターン
_SENTENCE_ENDINGS = re.compile(
    r'(ます|です|ました|でした|ません|ください'
    r'|した|ない|ある|いる|する|せる|れる|られる'
    r'|ている|ていた|ておく|てある|ていく|てくる'
    r'|のだ|のです|んです|だろう|でしょう)$'
)

_HIRAGANA = re.compile(r'[\u3041-\u3096]')
_KANJI_ONE = re.compile(r'^[\u4E00-\u9FFF々〆〇]$')
_RE_JA_TE_COMMA_TAIL = re.compile(r'(て|で)[、,]$')


def _ja_sentence_already_closed_by_terminal_punct(s: str) -> bool:
    """? / ！ 等で既に文が閉じており、さらに「。」を足さない（ASCII と全角の両方）。"""
    t = (s or "").rstrip()
    if not t:
        return False
    if t.endswith('...') or t.endswith('…'):
        return True
    return t[-1] in ('?', '!', '？', '！', '…')


def _ja_skip_period_after_te(u: str) -> bool:
    v = u.strip().rstrip('。．.!?！？')
    if len(v) <= 1 or v[-1] not in 'てで':
        return True
    b = v[:-1]
    if _HIRAGANA.search(b):
        return False
    return not (len(b) == 1 and bool(_KANJI_ONE.match(b)))


def _maybe_close_ja_te_de_period(text: str) -> str:
    s = text.rstrip()
    if not s or s.endswith(('て。', 'で。', '、', ',')):
        return text
    if s[-1] not in 'てで' or _ja_skip_period_after_te(s):
        return text
    return s + '。'

# Groq タイムアウト (秒)
_GROQ_TIMEOUT = 30.0
_HAS_JAPANESE = re.compile(r'[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF]')
_JA_SCRIPT_CHAR = re.compile(r'[\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF]')

# 小数・桁区切り（句読点置換から除外）
_NUMERIC_COMMA_PERIOD = re.compile(
    r'\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+',
)
_JA_PROTECT_SPAN = re.compile(
    r'https?://[A-Za-z0-9._~:/?#\[\]@!$&\'()*+,;=%\-]+'
    r'|[A-Za-z][A-Za-z0-9]*(?:[+\-_.][A-Za-z0-9]+)+(?:\.[A-Za-z][A-Za-z0-9]*)*'
    r'|[A-Za-z]+\.[A-Za-z][A-Za-z0-9.]*'
    r'|\d+(?:-\d+)+'
    r'|\d{1,3}(?:,\d{3})+(?:\.\d+)?[A-Za-z]{0,4}'
    r'|\d+(?:\.\d+)?[A-Za-z]{0,4}'
    r'|\.{3}|…',
)
_JA_GREETING_ONLY = frozenset(
    {
        'こんにちは',
        'こんばんは',
        'おはよう',
        'おはようございます',
        'ありがとう',
        'ありがとうございます',
        'すみません',
        'ごめんなさい',
        'さようなら',
        'お疲れ',
        'お疲れさま',
        'お疲れ様',
        'はい',
        'いいえ',
        '了解',
    }
)

_WESTERN_LANGS = frozenset({'en', 'de', 'fr', 'es', 'pt', 'ru'})


def _apply_numeric_placeholders(text: str) -> tuple[str, tuple[list[str], list[str]]]:
    from core.spoken_literals import mask_literal_spans

    masks: list[str] = []

    def _repl(m: re.Match[str]) -> str:
        masks.append(m.group(0))
        return f'__VNUM{len(masks) - 1}__'

    literal_masked, literal_masks = mask_literal_spans(text)
    protected = _JA_PROTECT_SPAN.sub(_repl, literal_masked)
    protected = _NUMERIC_COMMA_PERIOD.sub(_repl, protected)
    return protected, (literal_masks, masks)


def _restore_numeric_placeholders(
    text: str,
    masks: tuple[list[str], list[str]],
) -> str:
    from core.spoken_literals import restore_literal_spans

    literal_masks, numeric_masks = masks
    t = text
    for i, m in enumerate(numeric_masks):
        t = t.replace(f'__VNUM{i}__', m)
    return restore_literal_spans(t, literal_masks)


_JA_PREFECTURE = r'(?:北海道|東京都|京都府|大阪府|[一-龥]{2,3}県)'
_JA_STREET_NUMBER = r'[0-9０-９]+(?:[-－−ー][0-9０-９]+)+'
_JA_OTHER_PREFECTURE = r'(?:北海道|東京都|京都府|大阪府|[一-龥]{2,3}県)'


def _normalize_ja_street_number(raw: str) -> str:
    s = unicodedata.normalize('NFKC', raw or '')
    return s.replace('ー', '-').replace('−', '-')


def _cleanup_ja_address_punctuation(text: str) -> str:
    """住所の途中読点と、番地末尾の句点を除く。一般文の句読点は触らない。"""
    t = text or ''
    if not t:
        return t
    if not re.search(_JA_PREFECTURE, t):
        return t
    if not re.search(r'[市区町村]', t):
        return t
    if not re.search(_JA_STREET_NUMBER, t):
        return t
    t = re.sub(
        rf'([都道府県])、(?!{_JA_OTHER_PREFECTURE})(?=[^\s、。．.]{{1,12}}[市区町村郡])',
        r'\1',
        t,
    )
    t = re.sub(
        rf'([市区町村])、(?!{_JA_OTHER_PREFECTURE})(?=[\u4e00-\u9fff0-9０-９])',
        r'\1',
        t,
    )
    t = re.sub(r'、(?=[0-9０-９]+[-－−ー][0-9０-９])', '', t)
    t = re.sub(_JA_STREET_NUMBER, lambda m: _normalize_ja_street_number(m.group(0)), t)
    t = re.sub(rf'({_JA_STREET_NUMBER}|[0-9]+(?:-[0-9]+)+)[。．.]+$', r'\1', t)
    return t


def _collapse_ja_consecutive_punct(text: str) -> str:
    t = text or ''
    prev = None
    while prev != t:
        prev = t
        t = t.replace('、,', '、').replace(',、', '、')
        t = t.replace('、、', '、').replace(',,', ',')
        t = t.replace('。。', '。').replace('．。', '。').replace('。.','。')
        t = re.sub(r'[?？]+[。．.]+', '？', t)
        t = re.sub(r'[!！]+[。．.]+', '！', t)
        t = t.replace('?。', '？').replace('？。', '？')
        t = t.replace('!。', '！').replace('！。', '！')
    return t


def format_ja_common(text: str, *, close_endings: bool = True) -> str:
    """日本語の共通整形。保護 → 全半角 → 連続記号 → 任意で文末。冪等。"""
    if not text:
        return text
    from core.spoken_literals import repair_spoken_literals

    t = repair_spoken_literals(text)
    t = _normalize_punct_ja(t)
    t = _collapse_ja_consecutive_punct(t)
    t = _ja_reflow_instruct_punctuation(t)
    t = _ja_normalize_question_ending(t)
    t = _collapse_ja_consecutive_punct(t)
    if close_endings:
        t = TextProofreader._fix_ending(t)
    t = _cleanup_ja_address_punctuation(t)
    return _collapse_ja_consecutive_punct(t)


def format_ja_live_segment(text: str) -> str:
    """ライブ確定区間向け。開いた末尾は句点化しない。"""
    return format_ja_common(text, close_endings=False)


def _normalize_punct_ja(text: str) -> str:
    """日本語: ASCII , . を読点・句点へ。数値・連続ピリオド（…）は保護。"""
    if not text:
        return text
    from core.spoken_literals import repair_spoken_literals

    t = repair_spoken_literals(text)
    t = re.sub(r'\.{3,}', '…', t)
    t, masks = _apply_numeric_placeholders(t)
    t = t.replace(',', '、')
    t = t.replace('.', '。')
    t = t.replace('\uFF0C', '、')
    t = t.replace('\uFF0E', '。')
    return _restore_numeric_placeholders(t, masks)


def _normalize_punct_zh(text: str) -> str:
    """中国語: ASCII , . を全角読点・句点へ。日本語読点「、」も「，」に寄せる。"""
    if not text:
        return text
    t = re.sub(r'\.{3,}', '…', text)
    t, masks = _apply_numeric_placeholders(t)
    t = t.replace(',', '\uFF0C')
    t = t.replace('.', '。')
    t = t.replace('\u3001', '\uFF0C')
    t = t.replace('\uFF0E', '。')
    return _restore_numeric_placeholders(t, masks)


def _normalize_punct_ko(text: str) -> str:
    """韓国語: 日本語・中国語向け句読点を半角 , . に寄せる。"""
    if not text:
        return text
    t = re.sub(r'\.{3,}', '…', text)
    t, masks = _apply_numeric_placeholders(t)
    t = t.replace('\u3001', ',')
    t = t.replace('\uFF0C', ',')
    t = t.replace('。', '.')
    t = t.replace('\uFF0E', '.')
    return _restore_numeric_placeholders(t, masks)


def _normalize_punct_western(text: str) -> str:
    """欧文・ロシア語: CJK 系の読点・句点を ASCII に寄せる。"""
    if not text:
        return text
    t = text.replace('\u3001', ',')
    t = t.replace('\uFF0C', ',')
    t = t.replace('。', '.')
    t = t.replace('\uFF0E', '.')
    return t


def _normalize_commas_periods_for_lang(text: str, lang: str) -> str:
    """設定言語に合わせ、転写に混ざる不適切な句読点をその言語の慣例へ寄せる。"""
    if not text or not lang:
        return text
    lc = lang.lower().strip()
    if lc.startswith('zh'):
        return _normalize_punct_zh(text)
    if lc == 'ja':
        return _normalize_punct_ja(text)
    if lc == 'ko':
        return _normalize_punct_ko(text)
    if lc in _WESTERN_LANGS:
        return _normalize_punct_western(text)
    return text


def _ascii_commas_periods_to_japanese(text: str, lang: str) -> str:
    """後方互換名。`_normalize_commas_periods_for_lang` と同一。"""
    return _normalize_commas_periods_for_lang(text, lang)


_JA_COMPOUND_CLOSER = re.compile(
    r'(?:ください|下さい|なさい|願いします|願いいたします|お願いします)[。．]?\s*$',
)


def _ja_segment_looks_complete(segment: str) -> bool:
    """句点で区切られた一塊が、そのまま一文として成立するか（簡易）。"""
    s = (segment or "").strip()
    if not s:
        return False
    if _SENTENCE_ENDINGS.search(s):
        return True
    if re.search(
        r'(?:ください|下さい|なさい|願いします|願いいたします|お願いします)[!！…]*$',
        s,
    ):
        return True
    if re.search(r'(?:ないで|して|しろ|せよ|するな)[!！…]*$', s):
        return True
    return False


def _ja_split_segments_by_periods(t: str) -> tuple[list[str], list[str]] | None:
    ch = re.split(r'([。．])', t)
    if len(ch) < 3:
        return None
    segs: list[str] = []
    puncts: list[str] = []
    i = 0
    n = len(ch)
    while i < n:
        if i + 1 < n and ch[i + 1] in "。．":
            segs.append(ch[i].strip())
            puncts.append(ch[i + 1])
            i += 2
        else:
            if ch[i].strip():
                segs.append(ch[i].strip())
            i += 1
    n_s, n_p = len(segs), len(puncts)
    if n_s < 2 or n_p not in (n_s, n_s - 1):
        return None
    return segs, puncts


def _ja_reflow_instruct_punctuation(text: str) -> str:
    """注意・依頼文で、体言止め等の不自然な中間「。」を「、」に寄せる（転写向け）。"""
    t = (text or "").rstrip()
    if not t or not re.search(r'[。．]', t):
        return text
    if not _JA_COMPOUND_CLOSER.search(t):
        return text
    parsed = _ja_split_segments_by_periods(t)
    if not parsed:
        return text
    segs, puncts = parsed
    n_s, n_p = len(segs), len(puncts)
    parts: list[str] = []
    for j in range(n_p):
        parts.append(segs[j])
        is_terminal = n_p == n_s and j == n_p - 1
        if is_terminal:
            parts.append(puncts[j])
        else:
            parts.append(
                '、' if not _ja_segment_looks_complete(segs[j]) else '。',
            )
    if n_p == n_s - 1:
        parts.append(segs[n_s - 1])
    return ''.join(parts).strip()


# 日本語 or 句読点・括弧の直後の ASCII「?」を全角「？」に寄せる
_JA_OK_BEFORE_QMARK = frozenset(
    "\u300d\u301f\uff09]\u0029\u3014\u3015\u3009\u30110123456789"
    "\uff10\uff11\uff12\uff13\uff14\uff15\uff16\uff17\uff18\uff19"
)


def _ja_normalize_question_ending(text: str) -> str:
    """疑問符の直後の句点（?。 / ？。 等）を除き、日本語文脈の ASCII ? を全角「？」に寄せる。"""
    t = (text or "").rstrip()
    if not t:
        return t
    # ASR が疑問語尾のあとに「。」だけ付ける、または . を _normalize_punct_ja で「。」にした直後
    t = re.sub(
        r'(でしょうか|だろうか|でしたか|ませんでしたか|ませんか|ましょうか|ですか|ますか|のか)'
        r'\s*([。．.]+)$',
        r'\1？',
        t,
    )
    # 疑問符の直後に来た句点（ASR・後処理の重複）を一つの全角疑問符に
    t = re.sub(r'[?？]+[ 　\t]*[。．.]+', '？', t)
    out: list[str] = []
    n = len(t)
    k = 0
    while k < n:
        c = t[k]
        if c != '?':
            out.append(c)
            k += 1
            continue
        nxt = t[k + 1] if k + 1 < n else ''
        # 空文字列は in に常に真になるため nxt があるときだけ判定
        if nxt and nxt[0] in '!！':
            out.append(c)
            k += 1
            continue
        if nxt and nxt[0] in '?？':
            out.append(c)
            k += 1
            continue
        prev = t[k - 1] if k > 0 else ''
        if bool(_JA_SCRIPT_CHAR.search(prev)) or prev in _JA_OK_BEFORE_QMARK:
            out.append('？')
        else:
            out.append('?')
        k += 1
    t = ''.join(out)
    # 語尾は疑問形だが ? も 。 も無い（_fix_ending が文末「。」だけ落とした後など）
    if t[-1] not in '?？':
        if re.search(
            r'(でしょうか|だろうか|でしたか|ませんでしたか|ませんか|ましょうか|ですか|ますか|のか)$',
            t,
        ):
            t = t + '？'
    return t


def _zh_normalize_question_ending(text: str) -> str:
    """中国語: 疑問語尾のあとに「。」「.」だけ付く ASR を「？」へ寄せる。"""
    t = (text or "").rstrip()
    if not t:
        return text
    _zh_q_tail = (
        '可以吗|行吗|好吗|对吧|是不是|有没有|要不要|能不能|怎么样|怎麼樣|'
        '为何|為何|什么|什麼|怎么|怎麼|多少|哪裡|哪里|幾個|几个|'
        '吗|嗎|呢|嘛'
    )
    t = re.sub(
        rf'({_zh_q_tail})\s*([。．.]+)$',
        r'\1？',
        t,
    )
    t = re.sub(r'[?？]+[ 　\t]*[。．.]+', '？', t)
    if t[-1] not in '?？':
        if re.search(rf'({_zh_q_tail})$', t):
            t = t + '？'
    return t


def _ko_normalize_question_ending(text: str) -> str:
    """韓国語: 疑問語尾のあとに「.」「。」だけ付く ASR を「?」へ寄せる。"""
    t = (text or "").rstrip()
    if not t:
        return text
    t = re.sub(
        r'(습니까|입니까|었나요|었니|을까요|ㄹ까요|까요|지요|죠)'
        r'\s*([。.]+)$',
        r'\1?',
        t,
    )
    t = re.sub(r'[?？]+(\s*[。.]+)+\s*$', '?', t)
    if t[-1] not in '?？':
        if re.search(
            r'(습니까|입니까|었나요|을까요|ㄹ까요|까요|지요|죠)$',
            t,
        ):
            t = t + '?'
    return t


def _western_normalize_question_ending(text: str, lang: str) -> str:
    """欧文・ロシア語: 「?。」の重ねや、疑問なのに文末ピリオドだけ、を整理。"""
    t = (text or "").rstrip()
    if not t:
        return text
    lc = (lang or 'en').lower()
    t = re.sub(r'[?？]+(\s*[。.]+)+\s*$', '?', t)
    if t.endswith('?'):
        return t
    if not t.endswith('.') and not t.endswith('。'):
        return t
    core = t[:-1].rstrip()
    if not core:
        return t
    if lc == 'ru':
        t2 = re.sub(r'(\bли)\s*([。.]+)$', r'\1?', t)
        if t2 != t:
            return t2
        if re.search(r'\bли$', core) and '?' not in core:
            return core + '?'
        return t
    if lc != 'en':
        return t
    if '?' in core:
        return t
    if re.match(
        r'(?i)^(what|when|where|who|whom|whose|why|how|which)\s+(?!a\s|an\s)',
        core,
    ):
        return core + '?'
    if re.match(
        r'(?i)^(is|are|was|were)\s+(it|he|she|they|this|that|there|everything|anything)\b',
        core,
    ):
        return core + '?'
    if re.match(
        r'(?i)^(do|does|did|can|could|would|will|should|have|has|had)\s+'
        r'(you|we|they|it|he|she|i|people|things|this|that)\b',
        core,
    ):
        return core + '?'
    return t


class TextProofreader:
    """転写テキストの校正を管理するクラス。

    LLM 呼び出しは llm_client モジュール経由で行い、
    Groq API はフォールバックとして使用する。
    """

    def __init__(self):
        self._groq_client = None
        self._init_groq_client()

    def _init_groq_client(self) -> None:
        from core.api_config import get_groq_config
        api_key, base_url = get_groq_config()
        if not api_key:
            return
        try:
            from groq import Groq
            kwargs: dict = {'api_key': api_key, 'timeout': _GROQ_TIMEOUT}
            if base_url:
                kwargs['base_url'] = base_url
            self._groq_client = Groq(**kwargs)
        except (ImportError, Exception):
            pass

    def reinit_groq(self) -> None:
        """プロキシ設定変更後に Groq クライアントを再初期化する。"""
        self._groq_client = None
        self._init_groq_client()

    # ---------------------------------------------------------------------------
    # 公開メソッド
    # ---------------------------------------------------------------------------

    def proofread(self, text: str) -> str:
        """フル校正パイプライン（フィラー除去 → LLM 校正 → 文末・句読点の整形）。"""
        if not text or len(text.strip()) < 2:
            return text

        lang = settings_manager.get('language', 'ja')
        if not transcript_plausible_for_language(lang, text):
            # 設定言語と本文スクリプトが明らかに不一致（別言語幻覚・誤転写）。
            # 欧文向けフィラー・句読点整形に回すと表記が寄せられるため、重複除去のみ。
            text = self._remove_duplicates(text)
            return text.strip()

        text = self._remove_fillers_for_lang(text, lang)
        text = self._remove_duplicates(text)
        # LLM 前に句読点を整え、Predicted Outputs の一致率を上げ生成トークンを抑える
        text = _normalize_commas_periods_for_lang(text, lang)
        text = self._fix_punctuation_by_lang(text, lang)

        if len(text.strip()) > 15:
            text = self._fix_with_ai(text, lang)

        text = _normalize_commas_periods_for_lang(text, lang)
        text = self._fix_punctuation_by_lang(text, lang)
        return text

    def polish_local_only(self, text: str) -> str:
        """LLM を使わず、フィラー・重複・言語に応じた句読点整形のみ行う。"""
        from core.spoken_literals import repair_spoken_literals, spoken_at_symbol

        repaired = repair_spoken_literals(text or '')
        alone_at = spoken_at_symbol(repaired)
        if alone_at is not None:
            return alone_at
        text = repaired
        if not text or len(text.strip()) < 2:
            return text
        lang = settings_manager.get('language', 'ja')
        if not transcript_plausible_for_language(lang, text):
            text = self._remove_duplicates(text)
            return text.strip()
        text = self._remove_fillers_for_lang(text, lang)
        text = self._remove_duplicates(text)
        text = _normalize_commas_periods_for_lang(text, lang)
        text = self._fix_punctuation_by_lang(text, lang)
        return text

    def apply_post_pipeline(self, text: str) -> str:
        """パイプライン結果にローカル後処理のみ適用する（LLM 呼び出しなし）。

        パイプライン側の LLM は言語に応じて表記・誤認識修正まで担当する。
        ここではフィラー除去・重複除去・句読点整形をクライアント側で行う。
        """
        if not text:
            return text
        from core.spoken_literals import repair_spoken_literals, spoken_at_symbol

        repaired = repair_spoken_literals(text)
        alone_at = spoken_at_symbol(repaired)
        if alone_at is not None:
            return alone_at
        text = repaired
        lang = settings_manager.get('language', 'ja')
        text = _remove_labels(text)
        text = self._remove_fillers_for_lang(text, lang)
        text = self._remove_duplicates(text)
        text = _normalize_commas_periods_for_lang(text, lang)
        text = self._fix_punctuation_by_lang(text, lang)
        return text

    def get_available_api(self) -> str | None:
        """利用可能な校正 API を返す ('llm' | 'groq' | None)。"""
        import core.llm_client as llm_module
        if llm_module.llm_client.is_available():
            return 'llm'
        if self._groq_client:
            return 'groq'
        return None

    # ---------------------------------------------------------------------------
    # テキスト正規化
    # ---------------------------------------------------------------------------

    @staticmethod
    def _remove_fillers_for_lang(text: str, lang: str) -> str:
        """言語コードに応じたフィラー除去。`en` は欧文パターンのみ（ローマ字日本語向け）。"""
        if not text:
            return text
        if lang == 'ja':
            for pattern in _FILLER_PATTERNS_JA:
                text = re.sub(pattern, ' ', text, flags=re.IGNORECASE)
        elif lang == 'zh':
            for pattern in _FILLER_PATTERNS_ZH:
                text = re.sub(pattern, ' ', text)
        elif lang == 'ko':
            for pattern in _FILLER_PATTERNS_KO:
                text = re.sub(pattern, ' ', text)
        elif lang == 'auto':
            for pattern in _FILLER_PATTERNS_LATIN:
                text = re.sub(pattern, ' ', text, flags=re.IGNORECASE)
            if re.search(r'[\u3040-\u309F\u30A0-\u30FF]', text):
                for pattern in _FILLER_PATTERNS_JA:
                    text = re.sub(pattern, ' ', text, flags=re.IGNORECASE)
            if re.search(r'[\u4E00-\u9FFF]', text):
                for pattern in _FILLER_PATTERNS_ZH:
                    text = re.sub(pattern, ' ', text)
            if re.search(r'[\uAC00-\uD7AF]', text):
                for pattern in _FILLER_PATTERNS_KO:
                    text = re.sub(pattern, ' ', text)
        else:
            for pattern in _FILLER_PATTERNS_LATIN:
                text = re.sub(pattern, ' ', text, flags=re.IGNORECASE)
        return re.sub(r'\s+', ' ', text).strip()

    @staticmethod
    def _remove_duplicates(text: str) -> str:
        prev = None
        while prev != text:
            prev = text
            text = re.sub(r'\b(\w+)\s+\1\b', r'\1', text)
            text = re.sub(r'([。、，．,.!?！？])\1+', r'\1', text)
        return text

    @staticmethod
    def _fix_punctuation_western(text: str) -> str:
        """欧文系: カンマ・ピリオド前後のスペース、重複記号、先頭の大文字を適度に整える。"""
        t = text.strip()
        if not t:
            return t
        t = re.sub(r'\s+([,.;:!?])', r'\1', t)
        t = re.sub(r'([,.;:!?])([^\s\d.])', r'\1 \2', t)
        t = re.sub(r'\.{3,}', '...', t)
        if len(t) > 1 and t[0].isalpha() and t[0].islower():
            t = t[0].upper() + t[1:]
        elif len(t) == 1 and t.islower():
            t = t.upper()
        return re.sub(r'\s+', ' ', t).strip()

    @staticmethod
    def _fix_punctuation_zh(text: str) -> str:
        """中国語向け: 読点・句点まわりの空白と重複を整理。"""
        t = text.strip()
        if not t:
            return t
        t = re.sub(r'\s+([，。！？．])', r'\1', t)
        return re.sub(r'\s+', ' ', t).strip()

    @staticmethod
    def _fix_punctuation_ko(text: str) -> str:
        """韓国語: 欧文句読点ルールに近い整理＋句読点の重なり除去。"""
        t = TextProofreader._fix_punctuation_western(text)
        t = re.sub(r'([.。!！?？,，])\1+', r'\1', t)
        return t.strip()

    @staticmethod
    def _fix_punctuation_by_lang(text: str, lang: str) -> str:
        if not text:
            return text
        if lang == 'ja':
            return format_ja_common(text, close_endings=True)
        if lang == 'zh':
            text = _zh_normalize_question_ending(text)
            return TextProofreader._fix_punctuation_zh(text)
        if lang == 'ko':
            text = _ko_normalize_question_ending(text)
            return TextProofreader._fix_punctuation_ko(text)
        if lang == 'auto':
            if re.search(r'[\u3040-\u309F\u30A0-\u30FF]', text):
                return format_ja_common(text, close_endings=True)
            if re.search(r'[\uAC00-\uD7AF]', text):
                text = _ko_normalize_question_ending(text)
                return TextProofreader._fix_punctuation_ko(text)
            if re.search(r'[\u4E00-\u9FFF]', text):
                text = _zh_normalize_question_ending(text)
                return TextProofreader._fix_punctuation_zh(text)
            wlang = 'en'
            return TextProofreader._fix_punctuation_western(
                _western_normalize_question_ending(text, wlang),
            )
        wlang = lang if lang in _WESTERN_LANGS else 'en'
        return TextProofreader._fix_punctuation_western(
            _western_normalize_question_ending(text, wlang),
        )

    @staticmethod
    def _fix_ending(text: str) -> str:
        """文末の句点を補完・正規化する。"""
        raw = (text or '').rstrip()
        if not raw:
            return text
        ended_with_comma = raw.endswith(('、', ','))
        core = raw.rstrip('、，,')
        if _ja_sentence_already_closed_by_terminal_punct(core):
            return core
        stripped = re.sub(r'[。.]+$', '', core)
        if not stripped:
            return ''
        if stripped in _JA_GREETING_ONLY:
            return stripped
        from core.spoken_literals import utterance_skips_terminal_period

        if utterance_skips_terminal_period(stripped):
            return stripped
        complete = bool(_SENTENCE_ENDINGS.search(stripped)) or bool(
            re.search(
                r'(?:ください|下さい|なさい|願いします|願いいたします|お願いします)$',
                stripped,
            )
        )
        te_request = (
            stripped[-1:] in 'てで'
            and not _ja_skip_period_after_te(stripped)
        )
        if ended_with_comma:
            # 終端の読点は未完の接続として落とし、読点の有無だけでは句点化しない。
            if complete:
                return stripped + '。'
            return stripped
        if complete or te_request:
            return stripped + '。'
        return stripped

    # ---------------------------------------------------------------------------
    # LLM 校正
    # ---------------------------------------------------------------------------

    def _fix_with_ai(self, text: str, lang: str) -> str:
        """利用可能な LLM で校正を試みる（OpenAI → Groq フォールバック）。"""
        import core.llm_client as llm_module
        if llm_module.llm_client.is_available():
            result = self._call_llm(
                llm_module.llm_client._client,
                llm_module.llm_client.model,
                text,
                lang,
                use_prediction=True,
            )
            if result != text:
                logger.info("Text proofread (LLM)")
            return result

        if self._groq_client:
            from core.api_config import PROXY_LLM_MODEL
            result = self._call_llm(
                self._groq_client,
                PROXY_LLM_MODEL,
                text,
                lang,
                use_prediction=False,
            )
            if result != text:
                logger.info("Text proofread (Groq fallback)")
            return result

        return text

    def _call_llm(
        self, client, model: str, text: str, lang: str, *, use_prediction: bool,
        system_prompt_override: str | None = None,
        temperature: float = 0.1,
    ) -> str:
        """LLM に校正リクエストを送信する共通メソッド。

        use_prediction=True の場合、OpenAI Predicted Outputs で推論を高速化する。
        """
        try:
            # 校正は概ね入力と同長; 2× は過剰で上限だけ肥大化するため控えめに
            u = len(text)
            max_tokens = min(max(int(u * 1.22) + 72, 96), 800)
            if system_prompt_override is not None:
                system_prompt = system_prompt_override
            else:
                system_prompt = (
                    _PROOFREAD_SYSTEM_MSG if lang == 'ja' else _PROOFREAD_SYSTEM_MSG_NON_JA
                )
            user_content = text if lang == 'ja' else f'{lang}\n{text}'
            kwargs: dict = dict(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content},
                ],
                temperature=temperature,
                max_tokens=max_tokens,
            )
            if use_prediction:
                kwargs['prediction'] = {"type": "content", "content": text}

            from core.retry import call_with_retry
            response = call_with_retry(
                client.chat.completions.create,
                max_retries=2, base_delay=0.5,
                **kwargs,
            )

            _content = response.choices[0].message.content
            result = (_content or "").strip()
            result = _remove_labels(result)
            if lang != 'ja' and result and _HAS_JAPANESE.search(result):
                # 非日本語設定時に日本語へ翻訳された出力は破棄して原文を維持する。
                logger.warning(
                    "Discarded proofread output because it contained Japanese (lang=%s)",
                    lang,
                )
                return text
            if (
                lang == 'ja'
                and result
                and _HAS_JAPANESE.search(text)
                and not _HAS_JAPANESE.search(result)
                and re.search(r'[A-Za-z]{3,}', result)
            ):
                logger.warning(
                    "Discarded proofread output: Japanese transcript became Latin-only",
                )
                return text
            if result and proofread_looks_like_assistant_refusal(text, result):
                logger.warning(
                    "Discarded LLM proofread: assistant-style refusal, not transcript fix",
                )
                return text
            if result and proofread_too_divergent_from_transcript(text, result):
                logger.warning(
                    "Discarded LLM proofread: divergent from transcript (likely not a proofread)",
                )
                return text
            if result and proofread_adds_ungrounded_insertions(text, result):
                logger.warning(
                    "Discarded LLM proofread: transcript-unsupported insertions detected",
                )
                return text
            return result if result else text
        except Exception as e:
            logger.debug("LLM proofread failed: %s", e)
            return text


# ---------------------------------------------------------------------------
# モジュールレベルユーティリティ
# ---------------------------------------------------------------------------

def _remove_labels(text: str) -> str:
    """LLM が応答に付与しがちな「校正した文章:」等のラベルを除去する。"""
    if not text:
        return text
    return _LABEL_PATTERN.sub('', text).strip()


# シングルトンインスタンス
text_proofreader = TextProofreader()
