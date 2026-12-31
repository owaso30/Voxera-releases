"""ファイル名・アットマーク・日付区切りの修復と保護。"""
from core.proofreader import format_ja_common, text_proofreader
from core.sentence_split import split_sentences
from core.spoken_literals import (
    email_kana_to_hepburn,
    literal_stage_flags,
    log_literal_stage,
    needs_literal_paste,
    repair_spoken_literals,
    spoken_at_symbol,
)


def test_spoken_filename_dots_are_repaired():
    src = "abcドットpdfとdefドットpdfを結合して"
    assert repair_spoken_literals(src) == "abc.pdfとdef.pdfを結合して"
    polished = text_proofreader.polish_local_only(src)
    assert polished == "abc.pdfとdef.pdfを結合して"
    assert format_ja_common(polished) == polished


def test_spaced_and_extra_filename_dots():
    assert (
        text_proofreader.polish_local_only("abc . pdf と def . pdf を結合して")
        == "abc.pdfとdef.pdfを結合して"
    )
    assert "abc.pdfと" in text_proofreader.polish_local_only("abc.pdf.とdef.pdf.を結合して")


def test_normal_ascii_filenames_are_kept():
    for name in (
        "2026-12_report.csv",
        "foo.test.ts",
        "README.md",
        "archive.zip",
        "notes.customext",
    ):
        text = f"{name}を開いて"
        assert name in text_proofreader.polish_local_only(text)


def test_versions_urls_and_decimals_stay():
    assert "3.14" in text_proofreader.polish_local_only("比率は3.14です")
    assert "v1.1.2" in text_proofreader.polish_local_only("版はv1.1.2です")
    assert text_proofreader.polish_local_only("明日、v1.1.3を公開する。") == "明日、v1.1.3を公開する。"
    assert text_proofreader.polish_local_only("明日、V1.1.3を公開する。") == "明日、V1.1.3を公開する。"
    assert "https://example.com/a.pdf" in text_proofreader.polish_local_only(
        "詳細はhttps://example.com/a.pdfを見て"
    )


def test_sentence_split_keeps_filename_dots():
    parts = split_sentences("abc.pdfとdef.pdfを結合して。次へ進みます。")
    assert any("abc.pdf" in p and "def.pdf" in p for p in parts)
    spaced = split_sentences("abc . pdf を開く。次の文です。")
    assert any("abc . pdf" in p or "abc.pdf" in p for p in spaced)
    spoken_period = split_sentences("abc。pdfとdef。pdfを結合して。次へ進みます。")
    assert any("abc。pdf" in p and "def。pdf" in p for p in spoken_period)


def test_atmark_standalone_and_inline():
    for src in ("アットマーク", "あっとまーく", "＠", "@", "アットマーク。"):
        assert spoken_at_symbol(src) == "@"
        assert text_proofreader.polish_local_only(src) == "@"
    assert spoken_at_symbol("マーク") is None
    assert spoken_at_symbol("アット") is None
    assert (
        text_proofreader.polish_local_only("名前の前にアットマークを付けて")
        == "名前の前に@を付けて"
    )
    assert (
        repair_spoken_literals("foo アットマーク example ドット com に送って")
        == "foo@example.comに送って"
    )
    polished_mail = text_proofreader.polish_local_only(
        "foo アットマーク example ドット com に送って"
    )
    assert "foo@example.comに送って" in polished_mail
    raw_mail = "abcアットマークdefドットcom"
    assert repair_spoken_literals(raw_mail) == "abc@def.com"
    assert "abc@def.com" in text_proofreader.polish_local_only(raw_mail)
    assert repair_spoken_literals("abc.def.com") == "abc@def.com"
    raw_flags = literal_stage_flags(raw_mail)
    repaired_flags = literal_stage_flags("abc@def.com")
    dotted_flags = literal_stage_flags("abc.def.com")
    assert raw_flags["atmark_word"] == 1
    assert raw_flags["dot_word"] == 1
    assert raw_flags["ascii_email"] == 0
    assert repaired_flags["at"] == 1
    assert repaired_flags["ascii_email"] == 1
    assert dotted_flags["dotted_ascii"] == 1
    assert dotted_flags["at"] == 0
    assert dotted_flags["ascii_email"] == 0


def test_english_at_mark_email_patterns():
    assert repair_spoken_literals("s-abc at mark def.co.jp") == "s-abc@def.co.jp"
    assert repair_spoken_literals("s-abc,at,mark,def.com") == "s-abc@def.com"
    assert repair_spoken_literals("S-ABC AT MARK DEF.CO.JP") == "s-abc@def.co.jp"
    assert repair_spoken_literals("s-abc at-mark def.com") == "s-abc@def.com"
    assert repair_spoken_literals("s-abc atmark def.com") == "s-abc@def.com"
    assert repair_spoken_literals("www.example.com") == "www.example.com"
    assert repair_spoken_literals("abc.def.com") == "abc@def.com"
    assert repair_spoken_literals("s-abc at mark def") == "s-abc at mark def"
    prose = "Please look at mark the calendar and visit www.example.com."
    assert repair_spoken_literals(prose) == prose
    flags = literal_stage_flags("s-abc at mark def.co.jp")
    assert flags["at_mark_en"] == 1
    assert flags["ascii_email"] == 0


def test_literal_diag_hides_body_by_default(monkeypatch, caplog):
    import logging

    monkeypatch.delenv("VOXERA_LITERAL_DIAG_BODY", raising=False)
    with caplog.at_level(logging.INFO, logger="core.spoken_literals"):
        log_literal_stage("stt", "abcアットマークdefドットcom")
    joined = " ".join(record.getMessage() for record in caplog.records)
    assert "literal diag stage=stt" in joined
    assert "atmark_word=1" in joined
    assert "abcアットマークdefドットcom" not in joined


def test_date_slash_normalization():
    assert repair_spoken_literals("1989スラッシュ10スラッシュ3") == "1989/10/3"
    assert repair_spoken_literals("1989//10//3") == "1989/10/3"
    assert repair_spoken_literals("1989 ／／10 / 3") == "1989/10/3"
    assert repair_spoken_literals("10スラッシュ3") == "10/3"
    assert repair_spoken_literals("10/3") == "10/3"
    assert repair_spoken_literals("2024//02//29") == "2024/02/29"
    assert repair_spoken_literals("2023//02//29") == "2023//02//29"
    assert repair_spoken_literals("https://host/1989//10//3") == "https://host/1989//10//3"
    assert repair_spoken_literals("x//y") == "x//y"
    once = repair_spoken_literals("1989//10//3")
    assert repair_spoken_literals(once) == once
    assert text_proofreader.polish_local_only("1989//10//3") == "1989/10/3"
    assert text_proofreader.polish_local_only("10スラッシュ3") == "10/3"
    assert "2023//02//29" in text_proofreader.polish_local_only("2023//02//29")
    assert "https://host/1989//10//3" in text_proofreader.polish_local_only(
        "https://host/1989//10//3"
    )


def test_kana_email_utterances_become_ascii_address():
    expected = "koizumi@sosan.jp"
    for src in (
        "こいずみアットマークそさんドットジェイピー",
        "こいずみ、@、そさん。jp",
        "こいずみ、@、そさん、ドット、jp",
        "小泉アットマークそさんドットジェイピー",
    ):
        assert repair_spoken_literals(src) == expected
        assert expected in text_proofreader.polish_local_only(src)
        once = repair_spoken_literals(src)
        assert repair_spoken_literals(once) == once
        assert needs_literal_paste(once)
    assert email_kana_to_hepburn("こいずみ") == "koizumi"
    assert email_kana_to_hepburn("そさん") == "sosan"
    assert repair_spoken_literals("名前の前に@を付けて") == "名前の前に@を付けて"
    assert repair_spoken_literals("今日は@に行く") == "今日は@に行く"
    assert repair_spoken_literals("https://example.com/a.pdf") == "https://example.com/a.pdf"
    assert repair_spoken_literals("foo@example.comに送って") == "foo@example.comに送って"


def test_dotted_ascii_email_restore_and_protections():
    assert repair_spoken_literals("abc.def.com") == "abc@def.com"
    assert repair_spoken_literals("abc.def.comに送って") == "abc@def.comに送って"
    assert repair_spoken_literals("メールはabc.def.comです") == "メールはabc@def.comです"
    assert repair_spoken_literals("https://www.example.com") == "https://www.example.com"
    assert repair_spoken_literals("https://abc.def.com") == "https://abc.def.com"
    assert repair_spoken_literals("www.example.com") == "www.example.com"
    assert repair_spoken_literals("api.github.com") == "api.github.com"
    assert repair_spoken_literals("abc.pdf") == "abc.pdf"
    assert repair_spoken_literals("claude.md") == "claude.md"
    prose = "Please visit abc.def.com today."
    assert repair_spoken_literals(prose) == prose
    once = repair_spoken_literals("abc.def.com")
    assert repair_spoken_literals(once) == once
    assert needs_literal_paste(once)


def test_email_spans_are_lowercased_and_standalone_period_dropped():
    assert repair_spoken_literals("Abc@Def.com") == "abc@def.com"
    assert repair_spoken_literals("Koizumi@Sosan.JP") == "koizumi@sosan.jp"
    assert repair_spoken_literals("Abc@Def.com。") == "abc@def.com"
    assert repair_spoken_literals("abc@def.com。") == "abc@def.com"
    assert text_proofreader.polish_local_only("Abc@Def.com。") == "abc@def.com"
    assert text_proofreader.polish_local_only("abc@def.com。") == "abc@def.com"
    assert format_ja_common("abc@def.com。") == "abc@def.com"
    assert (
        text_proofreader.polish_local_only("abc@def.comに送ってください")
        == "abc@def.comに送ってください。"
    )
    assert (
        repair_spoken_literals("Abc@Def.comに送ってください。")
        == "abc@def.comに送ってください。"
    )


def test_atmark_residue_is_stripped_without_breaking_real_mark_domains():
    assert repair_spoken_literals("ota@marksosan.jp") == "ota@sosan.jp"
    assert repair_spoken_literals("ota@marcsosan.jp") == "ota@sosan.jp"
    assert repair_spoken_literals("ota@marxosan.jp") == "ota@sosan.jp"
    assert repair_spoken_literals("ota@mark sosan.jp") == "ota@sosan.jp"
    assert repair_spoken_literals("ota@marc sosan.jp") == "ota@sosan.jp"
    assert repair_spoken_literals("ota@marx sosan.jp") == "ota@sosan.jp"
    assert repair_spoken_literals("otaアットマークsosanドットjp") == "ota@sosan.jp"
    assert repair_spoken_literals("a@market.com") == "a@market.com"
    assert repair_spoken_literals("a@marketing.jp") == "a@marketing.jp"
    assert repair_spoken_literals("a@mark.com") == "a@mark.com"
    assert needs_literal_paste(repair_spoken_literals("ota@marksosan.jp"))
    once = repair_spoken_literals("ota@marksosan.jp")
    assert repair_spoken_literals(once) == once


def test_glued_atmark_mixed_email_keeps_following_japanese():
    src = "小泉、atmarksoさん。jpにメールを送って"
    expected = "koizumi@sosan.jpにメールを送って"
    assert repair_spoken_literals(src) == expected
    assert expected in text_proofreader.polish_local_only(src)
    once = repair_spoken_literals(src)
    assert repair_spoken_literals(once) == once
    assert needs_literal_paste(once)
    assert (
        repair_spoken_literals("明日、v1.1.3を公開する。")
        == "明日、v1.1.3を公開する。"
    )
    assert (
        repair_spoken_literals("小泉、atmarkそさん。jpにメールを送って")
        == expected
    )
    assert (
        repair_spoken_literals("小泉アットマークそさんドットjpにメールを送って")
        == expected
    )
    assert repair_spoken_literals("otaatmarksosan.jp") == "ota@sosan.jp"
    assert repair_spoken_literals("atmarksoさん") == "atmarksoさん"
    prose = "Please look at mark the calendar and visit www.example.com."
    assert repair_spoken_literals(prose) == prose
    assert repair_spoken_literals("www.example.com") == "www.example.com"
    assert repair_spoken_literals("api.github.com") == "api.github.com"
    assert repair_spoken_literals("abc.pdf") == "abc.pdf"
    assert repair_spoken_literals("claude.md") == "claude.md"
    assert repair_spoken_literals("abc@def.com") == "abc@def.com"


def test_literal_paste_detects_at_and_date_but_not_filename_alone():
    assert not needs_literal_paste("abc.pdfとdef.pdfを結合して")
    assert not needs_literal_paste("claude.mdをagents.mdに統合してください。")
    assert needs_literal_paste("foo@example.comに送って")
    assert needs_literal_paste("1989/10/3")
    assert not needs_literal_paste("今日はいい天気です")
