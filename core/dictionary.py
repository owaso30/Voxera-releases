"""
辞書管理モジュール（Aqua Voice互換仕様）

音声認識プロセスへの介入により、辞書を認識精度向上に活用します。
- 認識優先単語: 単語を追加するだけで、音声認識時に優先して認識（発音登録不要）
- 最大800語を認識に利用（Free / Pro 共通）
"""
import logging
import os
import re
import unicodedata
from functools import lru_cache
from itertools import product

from core.app_paths import get_data_dir

logger = logging.getLogger(__name__)

try:
    import jaconv
except ImportError:
    jaconv = None  # type: ignore

# ASR / 製品名でよく使う英単語→カタカナ（jaconv の音写しと異なることが多い）
_LOAN_WORD_KATA: dict[str, str] = {
    "voice": "ボイス",
    "whisper": "ウィスパー",
    "flow": "フロー",
    # 短い英単語は jaconv がローマ字誤分解しがち（例: code→コデ, claude→ッラウデ）
    "code": "コード",
    "claude": "クロード",
    "cloud": "クラウド",
}

# 同一英語に対し、ASR が別表記で出すことがあるカタカナ（固有名・同音混同）
_LOAN_WORD_KATA_ALTS: dict[str, tuple[str, ...]] = {
    # Claude / Cloud の取り違えで「クラウド」になることがある
    "claude": ("クラウド",),
}

# 和文セグメントの最長走査（読み照合用）
_JA_READING_UNIFY_MAX_LEN = 32
_JP_SEGMENT_RE = re.compile(
    r"^[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff\uff00-\uffef\u31f0-\u31ff]+$",
)
_HAS_JA_SCRIPT = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")

# Whisperのpromptは224トークン制限。日本語は約1.5トークン/文字として安全マージン
MAX_PROMPT_CHARS = 300  # 約200トークン程度
MAX_RECOGNITION_WORDS = 800
def get_data_file_path():
    """
    辞書ファイルのパスを取得

    Returns:
        str: 辞書ファイルのパス
    """
    return os.path.join(get_data_dir(), 'dictionary.json')


DATA_FILE = get_data_file_path()


def _stable_sort_words_for_whisper_prompt(words: list[str]) -> list[str]:
    """
    Whisper 用プロンプトに載せる語の並びを、登録順に依存しないよう固定する。

    - 短い語を先に（トークン枠内に多く入れやすい）
    - 同長は Unicode コードポイント順（同一集合なら常に同じ列）
    """
    clean = [(w or "").strip() for w in words if (w or "").strip()]
    return sorted(clean, key=lambda t: (len(t), t))


def _estimate_tokens(text: str) -> int:
    """
    テキストの概算トークン数を取得（Whisper tokenizerの近似）
    CJK・ハングル: 約1.5トークン/字、その他: 約0.4/字
    """
    cjk_hangul = len(
        re.findall(
            r'[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff\uac00-\ud7af]',
            text,
        ),
    )
    other_chars = len(text) - cjk_hangul
    return int(cjk_hangul * 1.5 + other_chars * 0.4)


def _format_whisper_dictionary_prompt(
    words: list[str],
    whisper_language: str | None,
) -> str:
    """転写言語に合わせた辞書・画面コンテキスト用の Whisper initial prompt。"""
    if not words:
        return ""
    lang = whisper_language or 'en'
    joined_comma = ', '.join(words)
    joined_ideographic = '、'.join(words)

    if lang == 'ja':
        return f'用語:{joined_ideographic}。'
    if lang == 'zh':
        return f'术语：{joined_ideographic}。'
    if lang == 'ko':
        return f'용어: {joined_comma}.'
    if lang == 'en':
        return f'Terms: {joined_comma}.'
    if lang == 'de':
        return f'Begriffe: {joined_comma}.'
    if lang == 'fr':
        return f'Termes: {joined_comma}.'
    if lang == 'es':
        return f'Términos: {joined_comma}.'
    if lang == 'pt':
        return f'Termos: {joined_comma}.'
    if lang == 'ru':
        return f'Термины: {joined_comma}.'
    return f'Terms: {joined_comma}.'


def _is_latin_like_recognition_word(word: str) -> bool:
    """辞書の英字・数字・区切りのみの語（カタカナ表記に直したい対象）。"""
    w = (word or "").strip()
    if len(w) < 2:
        return False
    if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", w):
        return False
    return bool(re.search(r"[A-Za-z]", w))


_MAX_KATAKANA_VARIANT_PRODUCT = 32


def _latin_token_katakana_candidates(token: str) -> list[str]:
    """英単語1つに対し、ASR が出しがちなカタカナ表記の候補（ローン語優先、jaconv は補助）。"""
    tl = (token or "").strip().lower()
    if not tl:
        return []
    seen: set[str] = set()
    out: list[str] = []

    def add(s: str) -> None:
        if s and s not in seen:
            seen.add(s)
            out.append(s)

    if tl in _LOAN_WORD_KATA:
        add(_LOAN_WORD_KATA[tl])
        for alt in _LOAN_WORD_KATA_ALTS.get(tl, ()):
            add(alt)
        return out

    if jaconv is not None:
        try:
            add(jaconv.hira2kata(jaconv.alphabet2kana(tl)))
        except Exception:
            pass
    return out


def _latin_token_to_katakana(token: str) -> str:
    """後方互換: 代表候補1つだけ。"""
    c = _latin_token_katakana_candidates(token)
    return c[0] if c else ""


def _split_latin_tokens_for_katakana(word: str) -> list[str]:
    """スペース・ハイフン区切りに加え、AquaVoice 形式の語を分割する。"""
    w = (word or "").strip()
    tok = [t for t in re.split(r"[\s\-]+", w) if t]
    if len(tok) == 1 and re.search(r"[a-z][A-Z]", tok[0]):
        camel_parts = re.findall(r"[A-Z][a-z]*|[a-z]+", tok[0])
        if len(camel_parts) >= 2:
            return camel_parts
    return tok


def _latin_word_to_katakana_variants(word: str) -> list[str]:
    """英字認識語に対し、ASR が出しがちなカタカナ表記の候補（複数）。

    「Aqua Voice」のようにスペース区切りの場合は語ごとに候補を取り、
    トークンごとの表記ゆれの直積（上限あり）で連結候補を作る。
    「AquaVoice」のように連結した語も CamelCase 分割して同様。
    """
    w = (word or "").strip()
    if not _is_latin_like_recognition_word(w):
        return []
    tokens = _split_latin_tokens_for_katakana(w)
    out: list[str] = []

    if len(tokens) >= 2:
        cand_lists = [_latin_token_katakana_candidates(t) for t in tokens]
        if all(cand_lists):
            n_prod = 0
            for combo in product(*cand_lists):
                if n_prod >= _MAX_KATAKANA_VARIANT_PRODUCT:
                    break
                parts = list(combo)
                if parts:
                    out.append("".join(parts))
                    if len(parts) >= 2:
                        out.append("・".join(parts))
                n_prod += 1

    if len(tokens) == 1:
        t0 = tokens[0]
        t0l = t0.lower()
        for single in _latin_token_katakana_candidates(t0):
            if single:
                out.append(single)
        if jaconv is not None and t0l.endswith("soft") and len(t0l) > 4:
            try:
                prefix = t0l[:-4]
                h2 = jaconv.alphabet2kana(prefix)
                out.append(jaconv.hira2kata(h2) + "ソフト")
            except Exception:
                pass

    seen: set[str] = set()
    uniq: list[str] = []
    for x in out:
        if x and x not in seen:
            seen.add(x)
            uniq.append(x)
    return uniq


def _fallback_terms_only(words: list[str], whisper_language: str | None) -> str:
    """トークン超過時: 日・中は 1 語 1 行（列挙 1 行の繰り返しを抑えやすい）。他言語はカンマ列挙。"""
    if not words:
        return ''
    lang = whisper_language or 'en'
    if lang == 'ja':
        return '\n'.join(f'用語:{w}。' for w in words)
    if lang == 'zh':
        return '\n'.join(f'术语：{w}。' for w in words)
    return ', '.join(words)


def _load_kakasi():
    """pykakasi（同音表記の読み取り）。未インストール時は None。"""
    try:
        from pykakasi import kakasi

        return kakasi()
    except Exception:
        return None


@lru_cache(maxsize=1)
def _get_kakasi():
    return _load_kakasi()


_SLASH_TRAIL_CHARS = "。．.、，,！!？?…・ 　"
_SLASH_READINGS = frozenset({"すらっしゅ", "すらっしゅー"})


def spoken_slash_symbol(text: str) -> str | None:
    """単独発話のスラッシュを半角 '/' にする。文中の語や '//' はそのまま。"""
    raw = unicodedata.normalize("NFKC", text or "").strip()
    if not raw:
        return None
    core = raw
    while core and core[-1] in _SLASH_TRAIL_CHARS:
        core = core[:-1].rstrip()
    if not core:
        return None
    if core == "/":
        return "/"
    if core.lower() == "slash":
        return "/"
    reading = _ja_hiragana_reading(core)
    if not reading:
        try:
            import jaconv

            reading = jaconv.kata2hira(core)
        except Exception:
            reading = core
    reading = unicodedata.normalize("NFKC", reading or "")
    if reading in _SLASH_READINGS:
        return "/"
    return None


@lru_cache(maxsize=16384)
def _ja_hiragana_reading(s: str) -> str:
    """pykakasi でひらがな読みに正規化（空＝失敗・非和文）。"""
    kks = _get_kakasi()
    if not kks or not s:
        return ""
    t = unicodedata.normalize("NFKC", s)
    try:
        out = "".join(p.get("hira", "") for p in kks.convert(t))
        return out
    except Exception:
        return ""


def _is_jp_surface_for_reading_unify(seg: str) -> bool:
    if not seg or len(seg) > _JA_READING_UNIFY_MAX_LEN:
        return False
    # 1文字は漢字の多義読み（例: 書→かき/しょ）が強く、誤置換の温床になりやすい。
    # 読み統一は 2 文字以上のセグメントに限定して安全側に倒す。
    if len(seg) < 2:
        return False
    return bool(_JP_SEGMENT_RE.match(seg))


def _ja_hira_to_canonical_for_unify(words: list[str]) -> dict[str, str]:
    """同一読みに登録語が1つだけのとき、その読み→正表記のマップ。

    同一読みで複数の登録語がある場合は空欄（誤置換防止のため自動では統一しない）。
    """
    if not _get_kakasi():
        return {}
    from collections import defaultdict

    by_read: dict[str, list[str]] = defaultdict(list)
    for w in words:
        w = (w or "").strip()
        if not w or _is_latin_like_recognition_word(w):
            continue
        if not _HAS_JA_SCRIPT.search(w):
            continue
        h = _ja_hiragana_reading(w)
        if not h:
            continue
        by_read[h].append(w)
    out: dict[str, str] = {}
    for h, ws in by_read.items():
        uniq = list(dict.fromkeys(ws))
        if len(uniq) == 1:
            out[h] = uniq[0]
    return out


def _ja_apply_reading_unify(text: str, words: list[str]) -> str:
    """認識登録の正表記に、同じ pykakasi 読みの表記を寄せる（汎用・語句に依らない）。"""
    canon = _ja_hira_to_canonical_for_unify(words)
    if not canon or not text:
        return text
    n = len(text)
    i = 0
    out: list[str] = []
    lmax = min(_JA_READING_UNIFY_MAX_LEN, n)
    while i < n:
        replaced = False
        for L in range(min(lmax, n - i), 0, -1):
            seg = text[i : i + L]
            if not _is_jp_surface_for_reading_unify(seg):
                continue
            h = _ja_hiragana_reading(seg)
            target = canon.get(h)
            if target is not None and seg != target:
                out.append(target)
                i += L
                replaced = True
                break
        if not replaced:
            out.append(text[i])
            i += 1
    return "".join(out)


def _index_of_dict_segment(segment: str, recognition_order: list[str]) -> int | None:
    """認識語の並び中での index（小文字揃えは英字系のみ）。"""
    s = (segment or "").strip()
    if not s:
        return None
    for i, w in enumerate(recognition_order):
        if s == w:
            return i
    if not _is_latin_like_recognition_word(s):
        return None
    sl = s.lower()
    for i, w in enumerate(recognition_order):
        if not _is_latin_like_recognition_word(w):
            continue
        if w.lower() == sl:
            return i
    return None


def _strip_dictionary_prompt_list_echo(
    text: str,
    recognition_order: list[str],
) -> str:
    """
    プロンプト上の「用語:…、…、…」列挙を ASR がそのまま繰り返すのを、転写テキスト側で弱める。

    句読点づきの**文**では多くの場合セグメントに辞書外が混ざるためそのまま。単語断片列だけが
    用語1、用語2…かつ辞書**登録順に連番**のとき、先頭語だけ残す（文は変更しない）。
    """
    t = (text or "").strip()
    if "、" not in t and "\uff0c" not in t:  # 、／，
        return text
    body = t.rstrip("。．. \u3002 \t\n\r")
    segs: list[str] = []
    for raw in re.split(r"[\u3001\uff0c]\s*", body):
        s = raw.strip().rstrip("。．. \u3002")
        if s:
            segs.append(s)
    if len(segs) < 2:
        return text
    idxs: list[int] = []
    for s in segs:
        j = _index_of_dict_segment(s, recognition_order)
        if j is None:
            return text
        idxs.append(j)
    for a, b in zip(idxs, idxs[1:]):
        if b != a + 1:
            return text
    return segs[0]


class DictionaryManager:
    """
    カスタム辞書マネージャー（Aqua Voice互換）

    認識優先単語を音声認識のpromptに渡し、認識精度を向上させます。
    """

    def __init__(self):
        self.recognition_words: list[str] = []  # 全登録語（最大800）
        self.free_active_words: list[str] = []  # 旧 Free 用（互換のため保持・同期のみ）
        self.phrase_replacements: dict[str, str] = {}  # 誤転写→正しい表記（任意）
        self.screen_context_enabled = True  # 画面認識の動的辞書
        self.load()

    def _dedupe_words(self, words: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for w in words:
            w = w.strip() if isinstance(w, str) else ''
            if not w or w in seen:
                continue
            seen.add(w)
            out.append(w)
        return out

    def _normalize_free_active(self) -> None:
        """互換: free_active_words を recognition_words に整合。"""
        pool = set(self.recognition_words)
        act = [w for w in self.free_active_words if w in pool]
        self.free_active_words = self._dedupe_words(act)

    def load(self):
        """メモリを空にする（ローカルファイルは読まない）。"""
        self.recognition_words = []
        self.free_active_words = []
        self.phrase_replacements = {}

    def apply_import_dict(self, data: dict) -> None:
        """クラウド / UI / IPC からの辞書オブジェクトを反映する。"""
        self.free_active_words = []
        if not isinstance(data, dict):
            self.recognition_words = []
            return

        self.recognition_words = data.get('recognition_words', []) or []
        pr = data.get('phrase_replacements')
        if isinstance(pr, dict):
            self.phrase_replacements = {
                str(k).strip(): str(v).strip()
                for k, v in pr.items()
                if isinstance(k, str) and isinstance(v, str)
                and str(k).strip() and str(v).strip()
            }
        else:
            self.phrase_replacements = {}
        raw_act = data.get('free_active_words')
        if isinstance(raw_act, list):
            self.free_active_words = [
                str(w).strip() for w in raw_act if isinstance(w, str) and str(w).strip()
            ]

        if not self.recognition_words:
            if 'recognition_words' not in data and 'replacements' not in data:
                for word, replacement in data.items():
                    if isinstance(replacement, str):
                        self.recognition_words.append(word)
                        if replacement and replacement not in self.recognition_words:
                            self.recognition_words.append(replacement)

        seen: set[str] = set()
        self.recognition_words = [
            w for w in self.recognition_words
            if w and (w not in seen and not seen.add(w))
        ][:MAX_RECOGNITION_WORDS]

        self._normalize_free_active()

    def apply_remote_pull_merged(self, remote: dict) -> None:
        """
        GET /sync/dictionary 反映専用。メモリ上の語＋サーバー返却の和集合で apply する。

        設定画面で登録直後、push 未反映の空／古い辞書を pull すると
        認識語が上書きで消え、転写の Whisper prompt に乗らない事象（pull のみの不整合）を防ぐ。
        UI / IPC からの data_import は従来どおり apply_import_dict（全置換）。
        """
        if not isinstance(remote, dict):
            return
        rw_r: list[str] = []
        for w in remote.get("recognition_words") or []:
            if isinstance(w, str) and w.strip():
                rw_r.append(w.strip())
        rw_l = [w.strip() for w in self.recognition_words if w and str(w).strip()]
        seen: set[str] = set()
        merged_rw: list[str] = []
        for w in rw_r + rw_l:
            if w not in seen:
                seen.add(w)
                merged_rw.append(w)
            if len(merged_rw) >= MAX_RECOGNITION_WORDS:
                break
        out_pr: dict[str, str] = {}
        for k, v in self.phrase_replacements.items():
            if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip():
                out_pr[k.strip()] = v.strip()
        pr_extra = remote.get("phrase_replacements")
        if isinstance(pr_extra, dict):
            for k, v in pr_extra.items():
                if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip():
                    out_pr[k.strip()] = v.strip()
        pool = set(merged_rw)
        fa: list[str] = []
        seen_f: set[str] = set()
        for w in (remote.get("free_active_words") or []):
            if not isinstance(w, str) or not w.strip():
                continue
            s = w.strip()
            if s in pool and s not in seen_f:
                seen_f.add(s)
                fa.append(s)
        for w in self.free_active_words:
            if w in pool and w not in seen_f:
                seen_f.add(w)
                fa.append(w)
        self.apply_import_dict(
            {
                "recognition_words": merged_rw,
                "phrase_replacements": out_pr,
                "free_active_words": fa,
            },
        )

    def to_sync_payload(self) -> dict:
        """クラウド同期用の辞書オブジェクト。"""
        return {
            'recognition_words': list(self.recognition_words),
            'free_active_words': list(self.free_active_words),
            'phrase_replacements': dict(self.phrase_replacements),
        }

    def save(self):
        """ログイン時はクラウドへ同期（ローカル JSON は書かない）。"""
        try:
            from core.account import account_manager
            if account_manager.is_logged_in:
                from core.sync import sync_manager  # type: ignore
                data = self.to_sync_payload()
                ok, msg = sync_manager.push_dictionary(data)
                if not ok:
                    logger.debug('Dictionary cloud sync failed: %s', msg)
        except Exception as e:  # noqa: BLE001
            logger.debug('Dictionary cloud sync error: %s', e)

    def _effective_recognition_words(self) -> list[str]:
        """認識・表記修正に使う語リスト（Free / Pro とも最大800語）。"""
        return list(self.recognition_words)

    def set_free_active_words(self, words: list[str]) -> bool:
        """互換: 旧クライアントが呼んでも同期用に保存するのみ。"""
        pset = set(self.recognition_words)
        clean: list[str] = []
        seen: set[str] = set()
        for w in words:
            w = w.strip() if isinstance(w, str) else ''
            if not w or w not in pset or w in seen:
                continue
            clean.append(w)
            seen.add(w)
        self.free_active_words = clean
        self._normalize_free_active()
        self.save()
        return True

    def add_word(self, word: str) -> bool:
        """
        認識優先単語を追加（発音登録不要）

        Args:
            word: 追加する単語

        Returns:
            bool: 追加成功時True、800語超過時False
        """
        word = word.strip()
        if not word:
            return False
        if word in self.recognition_words:
            return True
        if len(self.recognition_words) >= MAX_RECOGNITION_WORDS:
            return False
        self.recognition_words.append(word)

        self.save()
        return True

    def remove_word(self, word: str):
        """認識単語を削除（プールとアクティブの両方から）"""
        if word in self.recognition_words:
            self.recognition_words.remove(word)
        self.free_active_words = [w for w in self.free_active_words if w != word]
        self._normalize_free_active()
        self.save()

    def get_recognition_prompt(
        self,
        screen_words: list[str] | None = None,
        *,
        whisper_language: str | None = None,
    ) -> str:
        """
        音声認識用のprompt文字列を生成

        辞書の認識単語 + 画面コンテキストの単語を、224トークン制限内で結合します。
        語の並びは **登録順ではなく**（長さ→文字列の安定ソート）。辞書ブロックを画面語より前に置く。
        Whisperでは「文脈を含む文」形式のpromptが認識精度向上に効果的です。
        転写言語（Whisper の language）に合わせて接頭辞の言語を選ぶ。

        Args:
            screen_words: 画面から取得した動的単語リスト（オプション）
            whisper_language: Whisper API に渡す言語コード（en, ja, zh, ko, …）または None=自動検出

        Returns:
            str: Whisper APIのpromptに渡す文字列
        """
        rw = list(self._effective_recognition_words())
        screen_extra: list[str] = []
        if self.screen_context_enabled:
            try:
                from core.stt_prompt_hints import merge_prompt_hint_words

                screen_extra = merge_prompt_hint_words(
                    screen_words,
                    dictionary_words=rw,
                )
            except Exception:
                seen = set(rw)
                if screen_words:
                    for w in screen_words:
                        w = (w or "").strip()
                        if w and len(w) >= 2 and w not in seen:
                            screen_extra.append(w)
                            seen.add(w)
        words = _stable_sort_words_for_whisper_prompt(
            rw,
        ) + _stable_sort_words_for_whisper_prompt(screen_extra)

        if not words:
            return ""

        # 224トークン制限内に収める（完成形プロンプトで見積もり）
        # 先頭1語が巨大だと 1 件目で break し result_parts が空のまま → 辞書が ASR に一切乗らない
        # ため、入らない語はスキップして後続の短い語を試す
        result_parts: list[str] = []
        for word in words:
            trial = result_parts + [word]
            prompt_try = _format_whisper_dictionary_prompt(trial, whisper_language)
            if _estimate_tokens(prompt_try) <= 200:
                result_parts.append(word)
            else:
                continue

        if not result_parts and words:
            # words は安定ソート済み → 最短語が先頭
            w0 = (words[0] or "").strip()[: 120]
            if w0:
                result_parts = [w0]
                logger.warning(
                    "辞書: 1語あたりの枠制限のため、最小長の語を 120 字に切詰してプロンプトに含めた",
                )

        if not result_parts:
            return ""

        prompt = _format_whisper_dictionary_prompt(result_parts, whisper_language)
        if _estimate_tokens(prompt) > 224:
            prompt = _fallback_terms_only(result_parts, whisper_language)
        return prompt

    def apply(self, text: str) -> str:
        """
        転写テキストに辞書の表記を適用

        - phrase_replacements: 誤った連続表記を一括置換（最長一致優先）
        - 和語（認識登録1語/読み）: pykakasi 平仮名読みが同一の表記（誤用・カナ）を正表記へ
          （同じ読みで複数登録語がある場合は自動統一しない）
        - 英字認識語: ASR がカタカナで出した場合も登録表記（例: owasoft）へ戻す
        - 英数字を含む語: 大文字化等を登録表記に修正（従来どおり）
        - 登録語列挙の連打だけ（`語1、語2、…` が辞書順に隣、かつ他に辞書外が混ざらない）の整理
        """
        if not text:
            return text
        text = unicodedata.normalize("NFKC", text)
        slash = spoken_slash_symbol(text)
        if slash is not None:
            return slash
        from core.spoken_literals import repair_spoken_literals, spoken_at_symbol

        alone_at = spoken_at_symbol(text)
        if alone_at is not None:
            return alone_at
        text = repair_spoken_literals(text)
        # 1) 任意の誤転写→正表記
        pairs = sorted(
            self.phrase_replacements.items(),
            key=lambda kv: -len(kv[0]),
        )
        for wrong, right in pairs:
            if wrong in text:
                text = text.replace(wrong, right)
        words = self._effective_recognition_words()
        # 2) 和語: 同読み表記（汎用）→認識に登録した1語/読み
        text = _ja_apply_reading_unify(text, words)
        # 3) 英字語 → カタカナで出た場合を登録表記へ
        for word in words:
            if not _is_latin_like_recognition_word(word):
                continue
            for kata in _latin_word_to_katakana_variants(word):
                if kata and kata in text:
                    text = text.replace(kata, word)
        # 4) 英字のそのまま表記の大文字小文字揃え
        for word in words:
            if len(word) >= 2 and any(c.isalpha() for c in word):
                text = re.sub(re.escape(word), word, text, flags=re.IGNORECASE)
        # 5) 辞書 1 行列挙プロンプト由来の、登録語の連打だけを先頭 1 語に（文は 1)〜4) で弾かれる）
        text = _strip_dictionary_prompt_list_echo(text, words)
        return text


dictionary_manager = DictionaryManager()
