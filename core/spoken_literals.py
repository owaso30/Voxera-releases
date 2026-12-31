"""音声由来のファイル名・アットマーク・日付区切りを、句読点整形より前に確定する。"""
from __future__ import annotations

import calendar
import logging
import os
import re
import unicodedata

logger = logging.getLogger(__name__)

_KNOWN_EXTS = tuple(
    sorted(
        {
            "pdf",
            "png",
            "txt",
            "csv",
            "xlsx",
            "docx",
            "py",
            "ts",
            "js",
            "md",
            "json",
            "zip",
            "pptx",
            "jpg",
            "jpeg",
            "gif",
            "webp",
            "html",
            "css",
            "xml",
            "yml",
            "yaml",
        },
        key=len,
        reverse=True,
    )
)
_EXT_ALT = "|".join(re.escape(ext) for ext in _KNOWN_EXTS)
_PARTICLE_AFTER = r"(?:と|を|が|に|へ|で|の|は|も|や|から|まで|より)"
_AT_WORD = (
    r"(?:アット[\s・･]?マーク|あっと[\s・･]?まーく|あっとまーく|あっとマーク|"
    r"アットマーク|＠|@)"
)
_AT_WORD_RE = re.compile(
    r"(?:アット[\s・･]?マーク|あっと[\s・･]?まーく|あっとまーく|あっとマーク|"
    r"アットマーク|＠)",
    re.IGNORECASE,
)
_EN_AT_MARK_RE = re.compile(
    r"(?<![A-Za-z])at(?:[\s,.\-]*mark|mark)(?![A-Za-z])",
    re.IGNORECASE,
)
_DOT_WORD = r"(?:ドット|どっと|[.．。])"
_URL_RE = re.compile(r"https?://[^\s]+", re.IGNORECASE)
_EMAIL_RE = re.compile(
    r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}",
)
_VERSION_RE = re.compile(r"(?<![A-Za-z0-9])[vV]?\d+(?:\.\d+){1,3}(?![A-Za-z0-9.])")
_DECIMAL_RE = re.compile(r"(?<![A-Za-z0-9])\d+\.\d+(?![A-Za-z0-9])")
_ASCII_FILE_RE = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"[A-Za-z0-9][A-Za-z0-9_-]*"
    r"(?:\.[A-Za-z0-9][A-Za-z0-9_-]*)*"
    r"\.[A-Za-z][A-Za-z0-9]*"
    r"(?![A-Za-z0-9_])",
)
_SPOKEN_FILE_RE = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"([A-Za-z0-9][A-Za-z0-9_-]*)"
    r"\s*"
    + _DOT_WORD
    + r"\s*"
    r"(" + _EXT_ALT + r")"
    r"(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_DATE_SEP = r"(?:スラッシュ|すらっしゅー?|／|/)"
_YMD_RE = re.compile(
    r"(?<![0-9A-Za-z_/／])"
    r"(\d{4})"
    r"(?:\s*" + _DATE_SEP + r"\s*){1,2}"
    r"(\d{1,2})"
    r"(?:\s*" + _DATE_SEP + r"\s*){1,2}"
    r"(\d{1,2})"
    r"(?![0-9A-Za-z_/／])",
    re.IGNORECASE,
)
_MD_SPOKEN_RE = re.compile(
    r"(?<![0-9A-Za-z_/／])"
    r"(\d{1,2})"
    r"\s*(?:スラッシュ|すらっしゅー?|／)\s*"
    r"(\d{1,2})"
    r"(?![0-9A-Za-z_/／])",
    re.IGNORECASE,
)
_DATE_SPAN_RE = re.compile(
    r"(?<![0-9])\d{4}/\d{1,2}/\d{1,2}(?![0-9])|(?<![0-9])\d{1,2}/\d{1,2}(?![0-9])",
)
_SLASH_TRAIL = "。．.、，,！!？?…・ 　"


def _url_spans(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in _URL_RE.finditer(text or "")]


def _inside(spans: list[tuple[int, int]], index: int) -> bool:
    return any(start <= index < end for start, end in spans)


def _valid_ymd(year: int, month: int, day: int) -> bool:
    if year < 1 or month < 1 or month > 12 or day < 1:
        return False
    return day <= calendar.monthrange(year, month)[1]


def _valid_md(month: int, day: int) -> bool:
    if month < 1 or month > 12 or day < 1:
        return False
    last = 29 if month == 2 else calendar.monthrange(2024, month)[1]
    return day <= last


def repair_spoken_dates(text: str) -> str:
    """妥当な年月日・月日だけ、区切りを単一の半角スラッシュへ揃える。"""
    src = text or ""
    if not src:
        return src
    urls = _url_spans(src)

    def _ymd(m: re.Match[str]) -> str:
        if _inside(urls, m.start()):
            return m.group(0)
        year_s, month_s, day_s = m.group(1), m.group(2), m.group(3)
        if not _valid_ymd(int(year_s), int(month_s), int(day_s)):
            return m.group(0)
        return f"{year_s}/{month_s}/{day_s}"

    out = _YMD_RE.sub(_ymd, src)

    def _md(m: re.Match[str]) -> str:
        if _inside(_url_spans(out), m.start()):
            return m.group(0)
        month_s, day_s = m.group(1), m.group(2)
        if not _valid_md(int(month_s), int(day_s)):
            return m.group(0)
        return f"{month_s}/{day_s}"

    return _MD_SPOKEN_RE.sub(_md, out)


_EMAIL_DELIM_RE = re.compile(r"[\s、，,]+")
_EMAIL_AT_SEP_RE = re.compile(
    r"[\s、，,]*"
    r"(?:"
    r"アット[\s・･]?マーク|あっと[\s・･]?まーく|あっとまーく|あっとマーク|アットマーク|"
    r"at(?:[\s,.\-]*mark|mark)|"
    r"[@＠]"
    r")"
    r"[\s、，,]*",
    re.IGNORECASE,
)
_EMAIL_DOT_SEP_RE = re.compile(
    r"[\s、，,]*" + _DOT_WORD + r"[\s、，,]*",
    re.IGNORECASE,
)
_EMAIL_LOCAL_CHAR_RE = re.compile(r"[A-Za-z0-9._%+\-ぁ-んァ-ヶー一-龥]")
_EMAIL_LABEL_RE = re.compile(r"[A-Za-z0-9\-ぁ-んァ-ヶー一-龥]+")
_SPOKEN_DOT_IN_LABEL_RE = re.compile(r"ドット|どっと")
_EMAIL_ASCII_LOCAL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._%+\-]*")
_EMAIL_ASCII_LABEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-]*")
_KANJI_RE = re.compile(r"[一-龥]")
_EMAIL_PARTICLE_RE = re.compile(r"[はがをにへとでもや]")
_EMAIL_CONTEXT_AFTER_RE = re.compile(
    r"^(?:に送|へ送|まで送|宛て|メール|です|。|．|\.|に|へ)"
)
_EMAIL_CONTEXT_BEFORE_RE = re.compile(r"(?:メール|アドレス).{0,8}$")
_DOTTED_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+\-/\\:])"
    r"([A-Za-z0-9][A-Za-z0-9_-]*)"
    r"\."
    r"([A-Za-z0-9-]+)"
    r"\."
    r"(co\.jp|com|net|org|io|me|jp)"
    r"(?![A-Za-z0-9.\-])",
    re.IGNORECASE,
)
_SUBDOMAIN_PREFIXES = frozenset(
    {
        "www",
        "api",
        "app",
        "mail",
        "blog",
        "docs",
        "cdn",
        "static",
        "dev",
        "staging",
        "admin",
        "portal",
        "m",
        "ftp",
    }
)
_TLD_ALIASES = {
    "jp": "jp",
    "じぇいぴー": "jp",
    "co.jp": "co.jp",
    "しーおーじぇいぴー": "co.jp",
    "ne.jp": "ne.jp",
    "or.jp": "or.jp",
    "ac.jp": "ac.jp",
    "go.jp": "go.jp",
    "com": "com",
    "こむ": "com",
    "net": "net",
    "ねっと": "net",
    "org": "org",
    "おーあーるじー": "org",
    "io": "io",
    "me": "me",
}
_KNOWN_EMAIL_TLDS = frozenset(_TLD_ALIASES.values())
_HEPBURN_YOON = {
    "きゃ": "kya",
    "きゅ": "kyu",
    "きょ": "kyo",
    "ぎゃ": "gya",
    "ぎゅ": "gyu",
    "ぎょ": "gyo",
    "しゃ": "sha",
    "しゅ": "shu",
    "しょ": "sho",
    "じゃ": "ja",
    "じゅ": "ju",
    "じょ": "jo",
    "ちゃ": "cha",
    "ちゅ": "chu",
    "ちょ": "cho",
    "ぢゃ": "ja",
    "ぢゅ": "ju",
    "ぢょ": "jo",
    "にゃ": "nya",
    "にゅ": "nyu",
    "にょ": "nyo",
    "ひゃ": "hya",
    "ひゅ": "hyu",
    "ひょ": "hyo",
    "びゃ": "bya",
    "びゅ": "byu",
    "びょ": "byo",
    "ぴゃ": "pya",
    "ぴゅ": "pyu",
    "ぴょ": "pyo",
    "みゃ": "mya",
    "みゅ": "myu",
    "みょ": "myo",
    "りゃ": "rya",
    "りゅ": "ryu",
    "りょ": "ryo",
}
_HEPBURN_BASE = {
    "あ": "a",
    "い": "i",
    "う": "u",
    "え": "e",
    "お": "o",
    "か": "ka",
    "き": "ki",
    "く": "ku",
    "け": "ke",
    "こ": "ko",
    "が": "ga",
    "ぎ": "gi",
    "ぐ": "gu",
    "げ": "ge",
    "ご": "go",
    "さ": "sa",
    "し": "shi",
    "す": "su",
    "せ": "se",
    "そ": "so",
    "ざ": "za",
    "じ": "ji",
    "ず": "zu",
    "ぜ": "ze",
    "ぞ": "zo",
    "た": "ta",
    "ち": "chi",
    "つ": "tsu",
    "て": "te",
    "と": "to",
    "だ": "da",
    "ぢ": "ji",
    "づ": "zu",
    "で": "de",
    "ど": "do",
    "な": "na",
    "に": "ni",
    "ぬ": "nu",
    "ね": "ne",
    "の": "no",
    "は": "ha",
    "ひ": "hi",
    "ふ": "fu",
    "へ": "he",
    "ほ": "ho",
    "ば": "ba",
    "び": "bi",
    "ぶ": "bu",
    "べ": "be",
    "ぼ": "bo",
    "ぱ": "pa",
    "ぴ": "pi",
    "ぷ": "pu",
    "ぺ": "pe",
    "ぽ": "po",
    "ま": "ma",
    "み": "mi",
    "む": "mu",
    "め": "me",
    "も": "mo",
    "や": "ya",
    "ゆ": "yu",
    "よ": "yo",
    "ら": "ra",
    "り": "ri",
    "る": "ru",
    "れ": "re",
    "ろ": "ro",
    "わ": "wa",
    "ゐ": "i",
    "ゑ": "e",
    "を": "o",
    "ん": "n",
    "ゔ": "vu",
    "ぁ": "a",
    "ぃ": "i",
    "ぅ": "u",
    "ぇ": "e",
    "ぉ": "o",
    "ゃ": "ya",
    "ゅ": "yu",
    "ょ": "yo",
    "っ": "",
}


def _kata_to_hira_email(text: str) -> str:
    out: list[str] = []
    for ch in text or "":
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:
            out.append(chr(code - 0x60))
        else:
            out.append(ch)
    return "".join(out)


def _tld_lookup_key(token: str) -> str:
    key = unicodedata.normalize("NFKC", token or "").strip()
    key = _kata_to_hira_email(key).casefold()
    return key.replace(" ", "")


def _canonical_email_tld(token: str) -> str | None:
    return _TLD_ALIASES.get(_tld_lookup_key(token))


def _email_kana_reading(text: str) -> str:
    src = text or ""
    if not src:
        return ""
    if not _KANJI_RE.search(src):
        return _kata_to_hira_email(unicodedata.normalize("NFKC", src))
    try:
        from core.os_ime_input import to_hiragana

        converted = to_hiragana(src) or ""
    except Exception as e:
        logger.debug("email kanji reading failed: %s", e)
        converted = ""
    if not converted or _KANJI_RE.search(converted):
        return ""
    return _kata_to_hira_email(converted)


def _next_hepburn_mora(text: str, index: int) -> str:
    if index >= len(text):
        return ""
    pair = text[index : index + 2]
    if pair in _HEPBURN_YOON:
        return _HEPBURN_YOON[pair]
    return _HEPBURN_BASE.get(text[index], "")


def email_kana_to_hepburn(text: str) -> str | None:
    """メール専用のヘボン式。末尾の「ん」は n にし、IME 用 nn にはしない。"""
    src = _kata_to_hira_email(unicodedata.normalize("NFKC", text or ""))
    if not src:
        return None
    out: list[str] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch == "っ":
            nxt = _next_hepburn_mora(src, i + 1)
            if nxt.startswith("ch"):
                out.append("t")
            elif nxt and nxt[0] in "bcdfghjklmpqrstvwxyz":
                out.append(nxt[0])
            else:
                return None
            i += 1
            continue
        if ch == "ー":
            prev = "".join(out)
            vowel = next((c for c in reversed(prev) if c in "aeiou"), "")
            if not vowel:
                return None
            out.append(vowel)
            i += 1
            continue
        pair = src[i : i + 2]
        if pair in _HEPBURN_YOON:
            out.append(_HEPBURN_YOON[pair])
            i += 2
            continue
        if ch in _HEPBURN_BASE and ch != "っ":
            out.append(_HEPBURN_BASE[ch])
            i += 1
            continue
        if ch.isascii() and (ch.isalnum() or ch in "._%+-"):
            out.append(ch.lower() if ch.isalpha() else ch)
            i += 1
            continue
        return None
    roma = "".join(out)
    return roma or None


def _romanize_email_label(token: str) -> str | None:
    raw = _EMAIL_DELIM_RE.sub("", token or "")
    if not raw:
        return None
    tld = _canonical_email_tld(raw)
    if tld:
        return tld
    if _EMAIL_ASCII_LABEL_RE.fullmatch(raw) or _EMAIL_ASCII_LOCAL_RE.fullmatch(raw):
        return raw
    reading = _email_kana_reading(raw)
    if not reading:
        return None
    roma = email_kana_to_hepburn(reading)
    if not roma or not re.fullmatch(r"[a-z0-9._%+\-]+", roma):
        return None
    return roma


_EMAIL_JA_TAIL_RE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")


def _cut_email_label_before_japanese_tail(raw: str) -> str:
    """ドメイン末尾の TLD の直後に日本語が続くときは、TLD だけをラベルにする。"""
    if not raw:
        return raw
    ascii_tld = re.match(r"^([A-Za-z]{2,})(?=[\u3040-\u30ff\u4e00-\u9fff])", raw)
    if ascii_tld and _canonical_email_tld(ascii_tld.group(1)):
        return ascii_tld.group(1)
    for alias in sorted(_TLD_ALIASES, key=len, reverse=True):
        if not raw.startswith(alias) or len(raw) <= len(alias):
            continue
        rest = raw[len(alias) :]
        if rest and _EMAIL_JA_TAIL_RE.match(rest) and _canonical_email_tld(alias):
            return alias
    return raw


def _match_email_label(src: str, pos: int) -> tuple[str, int] | None:
    label_m = _EMAIL_LABEL_RE.match(src, pos)
    if not label_m:
        return None
    raw = label_m.group(0)
    cut = _SPOKEN_DOT_IN_LABEL_RE.search(raw)
    if cut:
        raw = raw[: cut.start()]
    raw = _cut_email_label_before_japanese_tail(raw)
    if not raw:
        return None
    return raw, pos + len(raw)


def _parse_email_domain(src: str, start: int) -> tuple[str, int] | None:
    labels: list[str] = []
    pos = start
    while pos < len(src):
        matched = _match_email_label(src, pos)
        if not matched:
            break
        labels.append(matched[0])
        pos = matched[1]
        dot_m = _EMAIL_DOT_SEP_RE.match(src, pos)
        if not dot_m:
            break
        nxt = dot_m.end()
        if nxt >= len(src) or _match_email_label(src, nxt) is None:
            break
        pos = nxt
    if len(labels) < 2:
        return None
    converted: list[str] = []
    last_two = (
        f"{_tld_lookup_key(labels[-2])}.{_tld_lookup_key(labels[-1])}"
        if len(labels) >= 2
        else ""
    )
    compound_tld = last_two if last_two in _KNOWN_EMAIL_TLDS else ""
    for idx, lab in enumerate(labels):
        if compound_tld and idx >= len(labels) - 2:
            converted.append(lab if lab.isascii() else (_canonical_email_tld(lab) or lab))
            continue
        if idx == len(labels) - 1:
            tld = _canonical_email_tld(lab)
            if not tld:
                return None
            if lab.isascii() and "." not in tld:
                converted.append(lab)
            else:
                converted.extend(tld.split("."))
            continue
        roma = _romanize_email_label(lab)
        if not roma:
            return None
        converted.append(roma)
    domain = ".".join(converted)
    parts = [part.lower() for part in domain.split(".")]
    if len(parts) >= 3 and ".".join(parts[-2:]) in _KNOWN_EMAIL_TLDS:
        return domain, pos
    if len(parts) >= 2 and parts[-1] in _KNOWN_EMAIL_TLDS:
        return domain, pos
    return None


def _local_start_before_at(src: str, at_start: int) -> int:
    pos = at_start
    while pos > 0 and src[pos - 1] in " \t\u3000、，,":
        pos -= 1
    end = pos
    while pos > 0 and _EMAIL_LOCAL_CHAR_RE.fullmatch(src[pos - 1]):
        pos -= 1
    return pos if pos < end else -1


def _email_candidate_allowed(src: str, start: int, end: int, local_raw: str) -> bool:
    stripped = src.strip()
    candidate = src[start:end]
    standalone = stripped == candidate or stripped.rstrip("。．.、，,") == candidate
    if standalone:
        return True
    before = src[:start]
    after = src[end:]
    if _EMAIL_CONTEXT_BEFORE_RE.search(before) or _EMAIL_CONTEXT_AFTER_RE.search(after):
        return True
    local_compact = _EMAIL_DELIM_RE.sub("", local_raw)
    if _EMAIL_ASCII_LOCAL_RE.fullmatch(local_compact):
        return True
    if _EMAIL_PARTICLE_RE.search(local_compact):
        return False
    return bool(local_compact)


def _repair_structured_spoken_emails(text: str) -> str:
    """かな・漢字・ASCII のメール候補を、汎用 @ 置換より前に確定する。"""
    src = text or ""
    if not src:
        return src
    urls = _url_spans(src)
    emails = [(m.start(), m.end()) for m in _EMAIL_RE.finditer(src)]
    pieces: list[str] = []
    last = 0
    for sep in _EMAIL_AT_SEP_RE.finditer(src):
        if sep.start() < last:
            continue
        if _inside(urls, sep.start()) or _inside(emails, sep.start()):
            continue
        local_start = _local_start_before_at(src, sep.start())
        if local_start < 0 or local_start < last:
            continue
        local_raw = src[local_start : sep.start()]
        parsed = _parse_email_domain(src, sep.end())
        if not parsed:
            continue
        domain, domain_end = parsed
        if not _email_candidate_allowed(src, local_start, domain_end, local_raw):
            continue
        local = _romanize_email_label(_EMAIL_DELIM_RE.sub("", local_raw))
        if not local or not re.fullmatch(r"[A-Za-z0-9._%+\-]+", local):
            continue
        pieces.append(src[last:local_start])
        pieces.append(f"{local}@{domain}".lower())
        last = domain_end
    pieces.append(src[last:])
    return "".join(pieces)


def _restore_dotted_email_at(text: str) -> str:
    """単独発話かメール文脈の 3 ラベルだけ、最初のドットを @ に戻す。"""
    src = text or ""
    if not src:
        return src
    urls = _url_spans(src)
    emails = [(m.start(), m.end()) for m in _EMAIL_RE.finditer(src)]
    stripped = src.strip()
    standalone_src = stripped.rstrip("。．.、，,")

    def _keep(m: re.Match[str]) -> bool:
        if _inside(urls, m.start()) or _inside(emails, m.start()):
            return True
        if m.group(1).lower() in _SUBDOMAIN_PREFIXES:
            return True
        prefix = src[: m.start()]
        if prefix.endswith(("://", "/", "\\", "`")):
            return True
        token = m.group(0)
        if standalone_src.lower() == token.lower():
            return False
        after = src[m.end() :]
        before = src[: m.start()]
        if _EMAIL_CONTEXT_AFTER_RE.search(after) or _EMAIL_CONTEXT_BEFORE_RE.search(before):
            return False
        return True

    def _repl(m: re.Match[str]) -> str:
        if _keep(m):
            return m.group(0)
        return f"{m.group(1)}@{m.group(2)}.{m.group(3)}".lower()

    return _DOTTED_EMAIL_RE.sub(_repl, src)


def repair_spoken_emails(text: str) -> str:
    """メールとして成立する範囲だけ @ とドメインのドットを確定する。"""
    src = text or ""
    if not src:
        return src
    src = _repair_structured_spoken_emails(src)
    urls = _url_spans(src)
    pattern = re.compile(
        r"(?<![A-Za-z0-9._%+\-])"
        r"([A-Za-z0-9._%+\-]+)"
        r"\s*(?:" + _AT_WORD + r"|アット[\s・･]?マーク|あっと[\s・･]?まーく)\s*"
        r"([A-Za-z0-9\-]+)"
        r"((?:\s*" + _DOT_WORD + r"\s*[A-Za-z0-9\-]+)+)"
        r"(?![A-Za-z0-9\-])",
        re.IGNORECASE,
    )

    def _email(m: re.Match[str]) -> str:
        if _inside(urls, m.start()):
            return m.group(0)
        local = m.group(1)
        first = m.group(2)
        rest = m.group(3)
        labels = [first]
        for part in re.finditer(
            r"\s*" + _DOT_WORD + r"\s*([A-Za-z0-9\-]+)",
            rest,
            flags=re.IGNORECASE,
        ):
            labels.append(part.group(1))
        if len(labels) < 2 or not re.fullmatch(r"[A-Za-z]{2,}", labels[-1]):
            return m.group(0)
        domain = ".".join(labels)
        tail = src[m.end() :]
        glued = f"{local}@{domain}".lower()
        if tail[:1] in " 　" and re.match(r"[ 　]+[ぁ-んァ-ン一-龥]", tail):
            return glued
        return glued

    repaired = pattern.sub(_email, src)
    repaired = _repair_english_at_mark_emails(repaired)
    repaired = _restore_dotted_email_at(repaired)
    # メール以外の文中アットマーク
    pieces: list[str] = []
    last = 0
    hold = _url_spans(repaired) + [(m.start(), m.end()) for m in _EMAIL_RE.finditer(repaired)]
    for m in _AT_WORD_RE.finditer(repaired):
        if _inside(hold, m.start()):
            continue
        pieces.append(repaired[last : m.start()])
        pieces.append("@")
        last = m.end()
    pieces.append(repaired[last:])
    return _normalize_email_spans(_strip_atmark_domain_residue("".join(pieces)))


def _repair_english_at_mark_emails(text: str) -> str:
    """英語の at mark だけを @ に戻す。欠落ドメインやピリオドだけの文字列は触らない。"""
    src = text or ""
    if not src:
        return src
    urls = _url_spans(src)
    pattern = re.compile(
        r"(?<![A-Za-z0-9._%+\-])"
        r"([A-Za-z0-9][A-Za-z0-9._%+\-]*)"
        r"[\s,]*"
        r"(?:at(?:[\s,.\-]*mark|mark))"
        r"[\s,]*"
        r"([A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+)"
        r"(?![A-Za-z0-9.\-])",
        re.IGNORECASE,
    )

    def _email(m: re.Match[str]) -> str:
        if _inside(urls, m.start()):
            return m.group(0)
        local = m.group(1)
        domain = m.group(2)
        labels = domain.split(".")
        if len(labels) < 2 or not re.fullmatch(r"[A-Za-z]{2,}", labels[-1]):
            return m.group(0)
        return f"{local}@{domain}".lower()

    return pattern.sub(_email, src)


_ATMARK_RESIDUE_PREFIXES = ("marx", "marc", "mark")
_ATMARK_REAL_DOMAIN_LABELS = frozenset(
    {
        "mark",
        "marc",
        "marx",
        "marks",
        "market",
        "markets",
        "marketing",
        "markdown",
        "marker",
        "markers",
        "markup",
        "marked",
        "marking",
        "marketplace",
        "marksman",
    }
)
_ATMARK_RESIDUE_RE = re.compile(
    r"(?<![A-Za-z0-9._%+\-])"
    r"([A-Za-z0-9][A-Za-z0-9._%+\-]*)"
    r"@"
    r"(mark|marc|marx)"
    r"(?:[\s,]+|(?=[A-Za-z0-9]))"
    r"([A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+)",
    re.IGNORECASE,
)


def _strip_atmark_domain_residue(text: str) -> str:
    """@ 直後に残った mark / marc / marx を、本物の mark 始まりドメインは残して除く。"""
    src = text or ""
    if not src or "@" not in src:
        return src
    urls = _url_spans(src)

    def _repl(m: re.Match[str]) -> str:
        if _inside(urls, m.start()):
            return m.group(0)
        local = m.group(1)
        prefix = (m.group(2) or "").lower()
        domain = m.group(3)
        labels = domain.split(".")
        first = labels[0]
        original_first = f"{prefix}{first}".lower()
        separated = bool(re.search(r"[\s,]", m.group(0)[m.group(0).find("@") + 1 :]))
        if original_first in _ATMARK_REAL_DOMAIN_LABELS:
            return m.group(0)
        if not separated and (len(first) < 3 or prefix not in _ATMARK_RESIDUE_PREFIXES):
            return m.group(0)
        if prefix == "marx" and first.lower() == "osan":
            labels[0] = "sosan"
        rebuilt = ".".join(labels)
        if len(labels) < 2 or not re.fullmatch(r"[A-Za-z]{2,}", labels[-1]):
            return m.group(0)
        return f"{local}@{rebuilt}".lower()

    return _ATMARK_RESIDUE_RE.sub(_repl, src)


def _normalize_email_spans(text: str) -> str:
    """明示メールと復元メールを小文字にし、単独発話の末尾句点を落とす。"""
    src = text or ""
    if not src:
        return src
    urls = _url_spans(src)

    def _lower(m: re.Match[str]) -> str:
        if _inside(urls, m.start()):
            return m.group(0)
        return m.group(0).lower()

    out = _EMAIL_RE.sub(_lower, src)
    stripped = out.strip()
    core = stripped.rstrip("。．.")
    if core != stripped and _EMAIL_RE.fullmatch(core):
        lead = out[: len(out) - len(out.lstrip())]
        trail = out[len(out.rstrip()) :]
        return f"{lead}{core}{trail}"
    return out


def repair_spoken_filenames(text: str) -> str:
    """既知拡張子の発話ドットを修復し、助詞が続く余分な末尾ドットを除く。"""
    src = text or ""
    if not src:
        return src
    urls = _url_spans(src)

    def _spoken(m: re.Match[str]) -> str:
        if _inside(urls, m.start()):
            return m.group(0)
        raw = m.group(0)
        # すでに ASCII の正常ファイル名なら触らない
        if re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_-]*\.[A-Za-z0-9]+",
            raw,
        ):
            return raw
        base = m.group(1)
        ext = m.group(2)
        return f"{base}.{ext.lower()}"

    out = _SPOKEN_FILE_RE.sub(_spoken, src)
    out = re.sub(
        r"([A-Za-z0-9][A-Za-z0-9_.-]*\.(?:" + _EXT_ALT + r"))[.．。](?=\s*" + _PARTICLE_AFTER + r")",
        r"\1",
        out,
        flags=re.IGNORECASE,
    )
    out = re.sub(
        r"([A-Za-z0-9][A-Za-z0-9_.-]*\.[A-Za-z][A-Za-z0-9]*)\s+(?=" + _PARTICLE_AFTER + r")",
        r"\1",
        out,
    )
    out = re.sub(
        r"(" + _PARTICLE_AFTER + r")\s+(?=[A-Za-z0-9])",
        r"\1",
        out,
    )
    return out


def repair_spoken_literals(text: str) -> str:
    """日付 → メール／アットマーク → ファイル名の順で修復する。冪等。"""
    src = text or ""
    if not src:
        return src
    out = repair_spoken_dates(src)
    out = repair_spoken_emails(out)
    out = repair_spoken_filenames(out)
    return out


def spoken_at_symbol(text: str) -> str | None:
    """単独発話のアットマークを半角 @ にする。アット／マーク単独は対象外。"""
    raw = unicodedata.normalize("NFKC", text or "").strip()
    if not raw:
        return None
    core = raw
    while core and core[-1] in _SLASH_TRAIL:
        core = core[:-1].rstrip()
    if not core:
        return None
    if core in {"@", "＠"}:
        return "@"
    compact = re.sub(r"[\s・･]", "", core)
    if _AT_WORD_RE.fullmatch(compact) or _AT_WORD_RE.fullmatch(core):
        return "@"
    return None


def find_ascii_filename_spans(text: str) -> list[tuple[int, int]]:
    """正規化済み ASCII ファイル名の範囲。メール・URL の内側は含めない。"""
    src = text or ""
    hold = _url_spans(src) + [(m.start(), m.end()) for m in _EMAIL_RE.finditer(src)]
    spans: list[tuple[int, int]] = []
    for m in _ASCII_FILE_RE.finditer(src):
        if _inside(hold, m.start()):
            continue
        spans.append((m.start(), m.end()))
    return spans


def find_literal_spans(text: str) -> list[tuple[int, int]]:
    """句読点・文境界から守る範囲。生テキストでも修復後でも使える。"""
    src = text or ""
    spans: list[tuple[int, int]] = []

    def _add(start: int, end: int) -> None:
        if start < end:
            spans.append((start, end))

    for rx in (
        _URL_RE,
        _EMAIL_RE,
        _ASCII_FILE_RE,
        _SPOKEN_FILE_RE,
        _YMD_RE,
        _DATE_SPAN_RE,
        _VERSION_RE,
        _DECIMAL_RE,
    ):
        for m in rx.finditer(src):
            _add(m.start(), m.end())
    for m in re.finditer(r"@", src):
        _add(m.start(), m.end())
    spans.sort()
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def index_inside_literal_span(text: str, index: int) -> bool:
    if index < 0:
        return False
    return _inside(find_literal_spans(text), index)


def mask_literal_spans(text: str) -> tuple[str, list[str]]:
    src = text or ""
    spans = find_literal_spans(src)
    if not spans:
        return src, []
    masks: list[str] = []
    parts: list[str] = []
    last = 0
    for start, end in spans:
        parts.append(src[last:start])
        masks.append(src[start:end])
        parts.append(f"__VLIT{len(masks) - 1}__")
        last = end
    parts.append(src[last:])
    return "".join(parts), masks


def restore_literal_spans(text: str, masks: list[str]) -> str:
    out = text or ""
    for i, raw in enumerate(masks):
        out = out.replace(f"__VLIT{i}__", raw)
    return out


def needs_literal_paste(text: str) -> bool:
    """@／メールと日付スラッシュを含む文字は貼り付けで保持する。ファイル名だけでは発火しない。"""
    src = text or ""
    if not src:
        return False
    if spoken_at_symbol(src) is not None:
        return True
    if "@" in src or "＠" in src:
        return True
    if _DATE_SPAN_RE.search(src) or _YMD_RE.search(src) or _MD_SPOKEN_RE.search(src):
        return True
    return False


def literal_stage_flags(text: str) -> dict[str, int]:
    """発話本文を含めず、メール表記がどの段階で変わったかを切り分ける印。"""
    src = text or ""
    return {
        "len": len(src),
        "at": int("@" in src or "＠" in src),
        "atmark_word": int(bool(_AT_WORD_RE.search(src))),
        "at_mark_en": int(bool(_EN_AT_MARK_RE.search(src))),
        "dot_word": int(("ドット" in src) or ("どっと" in src)),
        "ascii_email": int(bool(_EMAIL_RE.search(src))),
        "dotted_ascii": int(bool(re.search(r"[A-Za-z0-9\-]+\.[A-Za-z]{2,}", src))),
        "period": src.count(".") + src.count("．") + src.count("。"),
    }


def log_literal_stage(stage: str, text: str) -> None:
    """段階ごとの印だけを残す。本文は VOXERA_LITERAL_DIAG_BODY のときだけ出す。"""
    flags = literal_stage_flags(text)
    if not any(
        flags[key]
        for key in ("at", "atmark_word", "at_mark_en", "dot_word", "ascii_email", "dotted_ascii")
    ):
        return
    body_ok = (os.environ.get("VOXERA_LITERAL_DIAG_BODY") or "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    detail = " ".join(f"{key}={value}" for key, value in flags.items())
    if body_ok:
        logger.info("literal diag stage=%s %s body=%s", stage, detail, text)
        return
    logger.info("literal diag stage=%s %s", stage, detail)


def utterance_skips_terminal_period(text: str) -> bool:
    """ファイル結合などの短い依頼は、文末の自動句点を付けない。"""
    core = (text or "").rstrip().rstrip("、，,")
    core = re.sub(r"[。.]+$", "", core)
    if core.endswith("結合して") and (
        _ASCII_FILE_RE.search(core) or _SPOKEN_FILE_RE.search(core)
    ):
        return True
    if _EMAIL_RE.fullmatch(core):
        return True
    # 計画の例: 「名前の前に@を付けて」は自動句点を付けない
    return "@" in core and core.endswith("付けて")
