"""OS IME 流し込み: ローマ字変換・フォールバック・送信ガード。"""
from core.os_ime_input import (
    enable_ime_hiragana,
    hira_to_romaji,
    needs_paste_fallback,
    prepare_romaji_keys,
    probe_ifelanguage,
    send_romaji_then_space,
    to_hiragana,
    try_feed_os_ime,
)


def test_hira_to_romaji_gojuon_dakuten_youon():
    assert hira_to_romaji("あいうえお") == "aiueo"
    assert hira_to_romaji("かきくけこ") == "kakikukeko"
    assert hira_to_romaji("がぎぐげご") == "gagigugego"
    assert hira_to_romaji("ぱぴぷぺぽ") == "papipupepo"
    assert hira_to_romaji("きゃきゅきょ") == "kyakyukyo"
    assert hira_to_romaji("しゃしゅしょ") == "shashusho"
    assert hira_to_romaji("ちゃちゅちょ") == "chachucho"
    assert hira_to_romaji("じゃじゅじょ") == "jajujo"


def test_hira_to_romaji_hatsuon_sokuon_chouon_punct_small():
    assert hira_to_romaji("かんじ") == "kannji"
    assert hira_to_romaji("ほん") == "honn"
    assert hira_to_romaji("がっこう") == "gakkou"
    assert hira_to_romaji("まって") == "matte"
    assert hira_to_romaji("あっ") == "axtu"
    assert hira_to_romaji("あー") == "a-"
    assert hira_to_romaji("はい、そうです。") == "hai,soudesu."
    assert hira_to_romaji("ぁぃぅぇぉ") == "xa xi xu xe xo".replace(" ", "")
    assert hira_to_romaji("っあ") == "xtua"


def test_hira_to_romaji_empty_and_katakana():
    assert hira_to_romaji("") == ""
    assert hira_to_romaji("カタカナ") == "katakana"


def test_latin_mixed_needs_fallback():
    from core.os_ime_input import (
        has_latin_japanese_mix,
        prepare_mixed_ime_segments,
        split_latin_japanese_segments,
    )

    # 純ローマ字経路は英字混在を受け付けない。混在は専用経路で扱う。
    assert needs_paste_fallback("hello です") is True
    assert needs_paste_fallback("回答です") is False
    assert prepare_romaji_keys("Voice入力") is None
    assert has_latin_japanese_mix("hello です") is True
    assert has_latin_japanese_mix("回答です") is False
    assert split_latin_japanese_segments("APIを確認します") == [
        ("latin", "API"),
        ("jp", "を確認します"),
    ]
    mixed = prepare_mixed_ime_segments("APIを確認します")
    assert mixed is not None
    assert mixed[0] == ("paste", "API")
    assert mixed[1][0] == "ime"
    assert mixed[1][1].isascii()
    assert "a" <= mixed[1][1][0] <= "z"
    py_mixed = prepare_mixed_ime_segments("Pythonで書きます")
    assert py_mixed is not None
    assert py_mixed[0] == ("paste", "Python")
    url_mixed = prepare_mixed_ime_segments("このURLを開いて")
    assert url_mixed is not None
    assert ("paste", "URL") in url_mixed
    from core.os_ime_input import mixed_latin_can_stay_uncommitted

    assert mixed_latin_can_stay_uncommitted("APIを確認します") is True
    assert mixed_latin_can_stay_uncommitted("このURLを開いて") is True
    assert mixed_latin_can_stay_uncommitted("Pythonで書きます") is True
    assert mixed_latin_can_stay_uncommitted("hello です") is False
    assert mixed_latin_can_stay_uncommitted("iPhoneを使う") is False
    assert mixed_latin_can_stay_uncommitted("VS Codeを使ってGoogle Cloudを開く") is True
    assert mixed_latin_can_stay_uncommitted("Hello Worldをテストする") is True
    assert mixed_latin_can_stay_uncommitted("Hello です") is False
    assert prepare_mixed_ime_segments("hello world") is None
    assert needs_paste_fallback("") is True
    assert needs_paste_fallback("123") is True
    assert needs_paste_fallback("/") is True
    assert prepare_romaji_keys("/") is None


def test_inject_spoken_slash_pastes_single_slash(monkeypatch):
    pasted: list[str] = []
    fed: list[str] = []
    monkeypatch.setattr("core.injector.inject_text", lambda text: pasted.append(text))
    monkeypatch.setattr(
        "core.os_ime_input.try_feed_os_ime",
        lambda text: fed.append(text) or True,
    )
    from core.os_ime_input import inject_normal_text

    inject_normal_text("すらっしゅ")
    inject_normal_text("スラッシュ")
    inject_normal_text("/")
    assert fed == []
    assert pasted == ["/", "/", "/"]


def test_hiragana_conversion_failure_falls_back(monkeypatch):
    monkeypatch.setattr("core.os_ime_input.to_hiragana", lambda _t: "")
    assert prepare_romaji_keys("回答です") is None
    pasted = {"n": 0}

    def _paste(text: str) -> None:
        pasted["n"] += 1
        pasted["text"] = text

    monkeypatch.setattr("core.injector.inject_text", _paste)
    from core.os_ime_input import inject_normal_text

    inject_normal_text("回答です")
    assert pasted["n"] == 1
    assert pasted["text"] == "回答です"


def test_ime_send_guards(monkeypatch):
    sent: list[str] = []
    monkeypatch.setattr(
        "core.os_ime_input.send_romaji_then_space",
        lambda roma, **_k: sent.append(roma) or True,
    )
    monkeypatch.setattr(
        "core.os_ime_input.ensure_ime_hiragana_ready",
        lambda *_a, **_k: (False, "ime_open_unconfirmed"),
    )
    monkeypatch.setattr("core.os_ime_input.prepare_ime_romaji", lambda _t: "kaitou")
    monkeypatch.setattr("core.os_ime_input._wait_for_modifiers_released", lambda *_a, **_k: True)
    monkeypatch.setattr("core.os_ime_input._modifiers_released", lambda: True)
    monkeypatch.setattr("core.os_ime_input._resolve_ime_target", lambda *_a, **_k: 22)
    monkeypatch.setattr("core.os_ime_input._keyboard_layout_is_non_japanese", lambda *_a, **_k: False)
    assert try_feed_os_ime("回答") is False
    assert sent == []

    monkeypatch.setattr(
        "core.os_ime_input.ensure_ime_hiragana_ready",
        lambda *_a, **_k: (True, "ime_hiragana_on"),
    )
    assert try_feed_os_ime("回答") is True
    assert sent == ["kaitou"]

    assert send_romaji_then_space("") is False
    assert send_romaji_then_space("KAITOU") is False


def test_local_reading_and_polish_do_not_invent_digits():
    from core.proofreader import text_proofreader

    samples = (
        "一番大事です",
        "一緒に確認します",
        "ひとりで行きます",
        "十分です",
        "一部を直します",
        "会議は午後です",
        "マイクのテストです",
    )
    for src in samples:
        hira = to_hiragana(src)
        polished = text_proofreader.polish_local_only(src)
        roma = prepare_romaji_keys(src)
        assert not any(ch.isdigit() for ch in src)
        assert not any(ch.isdigit() for ch in hira), (src, hira)
        assert not any(ch.isdigit() for ch in polished), (src, polished)
        assert roma is None or not any(ch.isdigit() for ch in roma), (src, roma)


def test_ifelanguage_probe_does_not_crash():
    info = probe_ifelanguage()
    assert "created" in info
    assert "get_phonetic" in info
    hira = to_hiragana("回答")
    assert hira == "" or "かんじ" not in hira
    assert "か" in hira or hira == ""


def test_enable_ime_without_hwnd_is_safe(monkeypatch):
    monkeypatch.setattr(
        "ctypes.windll.user32.GetForegroundWindow",
        lambda: 0,
    )
    monkeypatch.setattr("core.os_ime_input._focused_target_hwnd", lambda: 0)
    assert enable_ime_hiragana(0) is False


def _stub_ime_ready_path(monkeypatch, *, open_status, conv_mode, ime_hwnd=11):
    monkeypatch.setattr("core.os_ime_input.prepare_romaji_keys", lambda _t: "kaitou")
    monkeypatch.setattr("core.os_ime_input.prepare_ime_romaji", lambda _t: "kaitou")
    monkeypatch.setattr("core.os_ime_input._focused_target_hwnd", lambda: 22)
    monkeypatch.setattr("core.os_ime_input.time.sleep", lambda _s: None)
    monkeypatch.setattr("core.os_ime_input._wait_for_modifiers_released", lambda *_a, **_k: True)
    monkeypatch.setattr("core.os_ime_input._modifiers_released", lambda: True)
    monkeypatch.setattr("core.os_ime_input._ensure_japanese_layout", lambda *_a, **_k: True)
    monkeypatch.setattr("core.os_ime_input._keyboard_layout_is_non_japanese", lambda *_a, **_k: False)
    monkeypatch.setattr("core.os_ime_input._nudge_ime_on_with_convert", lambda: None)
    monkeypatch.setattr(
        "ctypes.windll.imm32.ImmGetDefaultIMEWnd",
        lambda _hwnd: ime_hwnd,
    )
    monkeypatch.setattr("ctypes.windll.imm32.ImmGetContext", lambda _hwnd: 0)
    monkeypatch.setattr(
        "core.os_ime_input._ime_control",
        lambda _ime, cmd, value=0: (
            open_status
            if cmd == 0x0005
            else conv_mode
            if cmd == 0x0001
            else 1
        ),
    )
    sent: list[str] = []
    pasted: list[str] = []
    monkeypatch.setattr(
        "core.os_ime_input.send_romaji_then_space",
        lambda roma, **_k: sent.append(roma) or True,
    )
    monkeypatch.setattr("core.injector.inject_text", lambda text: pasted.append(text))
    return sent, pasted


def test_ime_open_unconfirmed_falls_back_to_paste(monkeypatch):
    from core.os_ime_input import inject_normal_text

    sent, pasted = _stub_ime_ready_path(monkeypatch, open_status=0, conv_mode=0x19)
    inject_normal_text("回答です")
    assert sent == []
    assert pasted == ["回答です"]


def test_ime_unavailable_falls_back_to_paste(monkeypatch):
    from core.os_ime_input import inject_normal_text

    sent, pasted = _stub_ime_ready_path(
        monkeypatch, open_status=1, conv_mode=0x19, ime_hwnd=0
    )
    inject_normal_text("回答です")
    assert sent == []
    assert pasted == ["回答です"]


def test_ime_alphanumeric_mode_falls_back_to_paste(monkeypatch):
    from core.os_ime_input import inject_normal_text

    sent, pasted = _stub_ime_ready_path(monkeypatch, open_status=1, conv_mode=0x08)
    inject_normal_text("回答です")
    assert sent == []
    assert pasted == ["回答です"]


def test_ime_open_succeeds_on_second_confirm(monkeypatch):
    from core.os_ime_input import inject_normal_text

    reads = {"open": 0}

    def _control(_ime, cmd, value=0):
        if cmd == 0x0005:
            reads["open"] += 1
            return 0 if reads["open"] == 1 else 1
        if cmd == 0x0001:
            return 0x19
        return 1

    monkeypatch.setattr("core.os_ime_input.prepare_romaji_keys", lambda _t: "kaitou")
    monkeypatch.setattr("core.os_ime_input.prepare_ime_romaji", lambda _t: "kaitou")
    monkeypatch.setattr("core.os_ime_input._focused_target_hwnd", lambda: 22)
    monkeypatch.setattr("core.os_ime_input.time.sleep", lambda _s: None)
    monkeypatch.setattr("core.os_ime_input._wait_for_modifiers_released", lambda *_a, **_k: True)
    monkeypatch.setattr("core.os_ime_input._modifiers_released", lambda: True)
    monkeypatch.setattr("core.os_ime_input._ensure_japanese_layout", lambda *_a, **_k: True)
    monkeypatch.setattr("core.os_ime_input._keyboard_layout_is_non_japanese", lambda *_a, **_k: False)
    monkeypatch.setattr("core.os_ime_input._nudge_ime_on_with_convert", lambda: None)
    monkeypatch.setattr("ctypes.windll.imm32.ImmGetDefaultIMEWnd", lambda _hwnd: 11)
    monkeypatch.setattr("ctypes.windll.imm32.ImmGetContext", lambda _hwnd: 0)
    monkeypatch.setattr("core.os_ime_input._ime_control", _control)
    sent: list[str] = []
    pasted: list[str] = []
    monkeypatch.setattr(
        "core.os_ime_input.send_romaji_then_space",
        lambda roma, **_k: sent.append(roma) or True,
    )
    monkeypatch.setattr("core.injector.inject_text", lambda text: pasted.append(text))

    inject_normal_text("回答です")
    assert sent == ["kaitou"]
    assert pasted == []
    assert reads["open"] >= 2


def test_ime_retry_exhausted_falls_back_to_paste(monkeypatch):
    from core.os_ime_input import ensure_ime_hiragana_ready, inject_normal_text

    sent, pasted = _stub_ime_ready_path(monkeypatch, open_status=0, conv_mode=0x19)
    ready, reason = ensure_ime_hiragana_ready()
    assert ready is False
    assert reason == "ime_open_unconfirmed"
    inject_normal_text("回答です")
    assert sent == []
    assert pasted == ["回答です"]


def test_ime_already_hiragana_skips_retry(monkeypatch):
    from core.os_ime_input import ensure_ime_hiragana_ready

    sleeps: list[float] = []
    sets: list[int] = []

    def _control(_ime, cmd, value=0):
        if cmd in (0x0002, 0x0006):
            sets.append(cmd)
            return 1
        if cmd == 0x0005:
            return 1
        if cmd == 0x0001:
            return 0x19
        return 1

    monkeypatch.setattr("core.os_ime_input._focused_target_hwnd", lambda: 22)
    monkeypatch.setattr(
        "core.os_ime_input.time.sleep",
        lambda sec: sleeps.append(float(sec)),
    )
    monkeypatch.setattr("core.os_ime_input._wait_for_modifiers_released", lambda *_a, **_k: True)
    monkeypatch.setattr("core.os_ime_input._modifiers_released", lambda: True)
    monkeypatch.setattr("core.os_ime_input._ensure_japanese_layout", lambda *_a, **_k: True)
    monkeypatch.setattr("core.os_ime_input._keyboard_layout_is_non_japanese", lambda *_a, **_k: False)
    monkeypatch.setattr("ctypes.windll.imm32.ImmGetDefaultIMEWnd", lambda _hwnd: 11)
    monkeypatch.setattr("ctypes.windll.imm32.ImmGetContext", lambda _hwnd: 0)
    monkeypatch.setattr("core.os_ime_input._ime_control", _control)

    ready, reason = ensure_ime_hiragana_ready()
    assert ready is True
    assert reason == "ime_hiragana_on"
    assert sleeps == []
    assert sets == []


def test_owner_phrases_hiragana_and_romaji_are_exact():
    cases = (
        ("明日の天気を教えて。", "あしたのてんきをおしえて。", "ashitanotennkiwooshiete."),
        ("確認しました", "かくにんしました", "kakuninnshimashita"),
        ("ありがとうございます", "ありがとうございます", "arigatougozaimasu"),
        ("日本語の変換テストです", "にほんごのへんかんてすとです", "nihonngonohennkanntesutodesu"),
    )
    for src, hira, roma in cases:
        got_hira = to_hiragana(src)
        got_roma = hira_to_romaji(got_hira)
        assert got_hira == hira, src
        assert got_roma == roma, src
        assert prepare_romaji_keys(src) == roma, src
        assert "nnnn" not in (got_roma or "")
        assert " " not in (got_roma or "")
        assert got_hira.count("ん") == (got_roma or "").count("nn")


def test_okonau_reading_not_iku_except_movement():
    assert to_hiragana("行ってください") == "おこなってください"
    assert to_hiragana("確認を行ってください") == "かくにんをおこなってください"
    assert to_hiragana("東京に行ってください") == "とうきょうにいってください"
    assert to_hiragana("明日の会議で行います") == "あしたのかいぎでおこないます"
    assert to_hiragana("学校へ行ってください") == "がっこうへいってください"
    assert to_hiragana("駅まで行って") == "えきまでいって"
    assert to_hiragana("帰って行ってください") == "かえっていってください"
    assert to_hiragana("作業を行っています") == "さぎょうをおこなっています"
    assert to_hiragana("作業を行っており") == "さぎょうをおこなっており"
    assert to_hiragana("確認を行った") == "かくにんをおこなった"
    assert to_hiragana("銀行") == "ぎんこう"
    assert to_hiragana("実行する") == "じっこうする"


def test_kyou_wa_not_konnichiwa():
    assert to_hiragana("今日は") == "きょうは"
    assert to_hiragana("今日は会議です") == "きょうはかいぎです"
    assert to_hiragana("こんにちは") == "こんにちは"


def test_hira_to_romaji_nn_before_consonant_and_vowel():
    assert hira_to_romaji("てんき") == "tennki"
    assert hira_to_romaji("あんな") == "annna"
    assert hira_to_romaji("しんよう") == "shinnyou"
    assert hira_to_romaji("ほんや") == "honnya"
    assert hira_to_romaji("んん") == "nnnn"


def test_send_romaji_splits_down_up_and_waits_before_space(monkeypatch):
    edges: list[tuple[int, bool]] = []
    sleeps: list[float] = []

    def _edge(vk: int, *, keyup: bool) -> None:
        edges.append((vk, keyup))

    monkeypatch.setattr("core.os_ime_input._send_vk_edge", _edge)
    monkeypatch.setattr("core.os_ime_input.time.sleep", lambda sec: sleeps.append(float(sec)))
    monkeypatch.setattr("core.os_ime_input._scan_for_vk", lambda _vk: 0)
    monkeypatch.setattr("core.os_ime_input._wait_for_ime_settle", lambda *_a, **_k: None)

    assert send_romaji_then_space("nn") is True
    n_vk = ord("N")
    space_vk = 0x20
    assert edges == [
        (n_vk, False),
        (n_vk, True),
        (n_vk, False),
        (n_vk, True),
        (space_vk, False),
        (space_vk, True),
    ]
    assert sleeps[-3] >= 0.04
    assert send_romaji_then_space("a i") is False
    assert send_romaji_then_space("a ") is False


def test_non_japanese_layout_is_not_treated_as_hiragana_ready(monkeypatch):
    from core.os_ime_input import ensure_ime_hiragana_ready, inject_normal_text

    sent, pasted = _stub_ime_ready_path(monkeypatch, open_status=1, conv_mode=0x19)
    monkeypatch.setattr("core.os_ime_input._keyboard_layout_is_non_japanese", lambda *_a, **_k: True)
    monkeypatch.setattr("core.os_ime_input._ensure_japanese_layout", lambda *_a, **_k: False)
    ready, reason = ensure_ime_hiragana_ready()
    assert ready is False
    assert reason == "ime_layout_not_japanese"
    inject_normal_text("回答です")
    assert sent == []
    assert pasted == ["回答です"]


def test_modifiers_down_skips_romaji_and_pastes(monkeypatch):
    from core.os_ime_input import inject_normal_text, try_feed_os_ime

    sent, pasted = _stub_ime_ready_path(monkeypatch, open_status=1, conv_mode=0x19)
    monkeypatch.setattr("core.os_ime_input._wait_for_modifiers_released", lambda *_a, **_k: False)
    monkeypatch.setattr("core.os_ime_input.prepare_romaji_keys", lambda _t: "kaitou")
    assert try_feed_os_ime("回答です") is False
    inject_normal_text("回答です")
    assert sent == []
    assert pasted == ["回答です"]


def test_convert_nudge_when_open_stays_unconfirmed(monkeypatch):
    from core.os_ime_input import ensure_ime_hiragana_ready

    nudges = {"n": 0}
    reads = {"open": 0}

    def _control(_ime, cmd, value=0):
        if cmd == 0x0005:
            reads["open"] += 1
            return 1 if nudges["n"] else 0
        if cmd == 0x0001:
            return 0x19
        return 1

    monkeypatch.setattr("core.os_ime_input._focused_target_hwnd", lambda: 22)
    monkeypatch.setattr("core.os_ime_input.time.sleep", lambda _s: None)
    monkeypatch.setattr("core.os_ime_input._wait_for_modifiers_released", lambda *_a, **_k: True)
    monkeypatch.setattr("core.os_ime_input._modifiers_released", lambda: True)
    monkeypatch.setattr("core.os_ime_input._ensure_japanese_layout", lambda *_a, **_k: True)
    monkeypatch.setattr("core.os_ime_input._keyboard_layout_is_non_japanese", lambda *_a, **_k: False)
    monkeypatch.setattr(
        "core.os_ime_input._nudge_ime_on_with_convert",
        lambda: nudges.__setitem__("n", nudges["n"] + 1),
    )
    monkeypatch.setattr("ctypes.windll.imm32.ImmGetDefaultIMEWnd", lambda _hwnd: 11)
    monkeypatch.setattr("ctypes.windll.imm32.ImmGetContext", lambda _hwnd: 0)
    monkeypatch.setattr("core.os_ime_input._ime_control", _control)

    ready, reason = ensure_ime_hiragana_ready()
    assert ready is True
    assert reason == "ime_hiragana_on"
    assert nudges["n"] == 1


def test_fast_path_sets_roman_when_missing(monkeypatch):
    from core.os_ime_input import ensure_ime_hiragana_ready

    mode = {"v": 0x09}
    sets: list[int] = []

    def _control(_ime, cmd, value=0):
        if cmd == 0x0002:
            sets.append(int(value))
            mode["v"] = int(value)
            return 1
        if cmd == 0x0006:
            return 1
        if cmd == 0x0005:
            return 1
        if cmd == 0x0001:
            return mode["v"]
        return 1

    monkeypatch.setattr("core.os_ime_input._focused_target_hwnd", lambda: 22)
    monkeypatch.setattr("core.os_ime_input.time.sleep", lambda _s: None)
    monkeypatch.setattr("core.os_ime_input._wait_for_modifiers_released", lambda *_a, **_k: True)
    monkeypatch.setattr("core.os_ime_input._ensure_japanese_layout", lambda *_a, **_k: True)
    monkeypatch.setattr("core.os_ime_input._keyboard_layout_is_non_japanese", lambda *_a, **_k: False)
    monkeypatch.setattr("ctypes.windll.imm32.ImmGetDefaultIMEWnd", lambda _hwnd: 11)
    monkeypatch.setattr("ctypes.windll.imm32.ImmGetContext", lambda _hwnd: 0)
    monkeypatch.setattr("core.os_ime_input._ime_control", _control)

    ready, reason = ensure_ime_hiragana_ready()
    assert ready is True
    assert reason == "ime_hiragana_on"
    assert sets
    assert sets[-1] & 0x10


def test_long_and_multi_sentence_prepare_romaji():
    long_text = (
        "本日は会議の内容を整理します。まず前回の決定事項を確認し、"
        "次に未完了の作業を洗い出します。担当と期限をはっきりさせて、"
        "関係者へ共有してください。質問があれば遠慮なく知らせてください。"
        "資料は会議の前日までに送付します。"
    )
    assert 100 <= len(long_text) <= 150
    roma = prepare_romaji_keys(long_text)
    assert roma is not None
    assert "。" not in roma
    assert roma.endswith(".")
    assert roma.count(".") >= 4
    from core.os_ime_input import prepare_ime_romaji

    assert prepare_ime_romaji(long_text) is None
    assert prepare_ime_romaji("明日の天気を教えて。") is not None


def test_spaces_and_question_mark_do_not_force_fallback():
    spaced = "はい。 いいえ。予定を教えて？"
    roma = prepare_romaji_keys(spaced)
    assert roma is not None
    assert " " not in roma
    assert "?" in roma
    assert needs_paste_fallback("hello です") is True
    from core.os_ime_input import prepare_mixed_ime_segments

    assert prepare_mixed_ime_segments("hello です") is not None


def test_question_sentence_romaji_keeps_mark():
    roma = prepare_romaji_keys("これは何ですか？")
    assert roma is not None
    assert roma.endswith("?")
    assert "korehananndesuka?" == roma


def test_send_romaji_question_mark_before_space(monkeypatch):
    edges: list[tuple[int, bool]] = []

    def _edge(vk: int, *, keyup: bool) -> None:
        edges.append((vk, keyup))

    monkeypatch.setattr("core.os_ime_input._send_vk_edge", _edge)
    monkeypatch.setattr("core.os_ime_input.time.sleep", lambda _s: None)
    monkeypatch.setattr("core.os_ime_input._scan_for_vk", lambda _vk: 0)
    monkeypatch.setattr("core.os_ime_input._wait_for_ime_settle", lambda *_a, **_k: None)

    assert send_romaji_then_space("kore?") is True
    space_vk = 0x20
    shift_vk = 0x10
    oem_2 = 0xBF
    space_at = edges.index((space_vk, False))
    q_at = edges.index((oem_2, False))
    assert q_at < space_at
    assert (shift_vk, False) in edges[:space_at]
    assert edges[-2:] == [(space_vk, False), (space_vk, True)]


def test_newline_latin_and_over_limit_fall_back():
    from core.os_ime_input import (
        _IME_MAX_COMPOSITION_CHARS,
        _IME_MAX_SOURCE_CHARS,
        prepare_ime_romaji,
    )

    assert prepare_romaji_keys("はい。\nいいえ。") is None
    assert needs_paste_fallback("はい。\nいいえ。") is True
    assert prepare_ime_romaji("はい。\nいいえ。") is None
    assert prepare_romaji_keys("OKです。") is None
    from core.os_ime_input import prepare_mixed_ime_segments

    assert prepare_mixed_ime_segments("OKです。") is not None
    too_long = "あ" * (_IME_MAX_SOURCE_CHARS + 1)
    assert needs_paste_fallback(too_long) is True
    assert prepare_romaji_keys(too_long) is None
    assert prepare_ime_romaji(too_long) is None
    assert prepare_ime_romaji("あ" * _IME_MAX_COMPOSITION_CHARS) is not None
    assert prepare_ime_romaji("あ" * (_IME_MAX_COMPOSITION_CHARS + 1)) is None


def test_newline_falls_back_to_whole_paste(monkeypatch):
    from core.os_ime_input import inject_normal_text

    sent: list[str] = []
    pasted: list[str] = []
    monkeypatch.setattr(
        "core.os_ime_input.send_romaji_then_space",
        lambda roma, **_k: sent.append(roma) or True,
    )
    monkeypatch.setattr("core.injector.inject_text", lambda text: pasted.append(text))
    monkeypatch.setattr(
        "core.os_ime_input.ensure_ime_hiragana_ready",
        lambda *_a, **_k: (True, "ime_hiragana_on"),
    )
    inject_normal_text("はい。\nいいえ。")
    assert sent == []
    assert pasted == ["はい。\nいいえ。"]


def test_try_feed_sends_one_space_and_never_enter(monkeypatch):
    keys: list[int] = []
    monkeypatch.setattr("core.os_ime_input.prepare_ime_romaji", lambda _t: "kaitou")
    monkeypatch.setattr("core.os_ime_input._wait_for_modifiers_released", lambda *_a, **_k: True)
    monkeypatch.setattr("core.os_ime_input._modifiers_released", lambda: True)
    monkeypatch.setattr(
        "core.os_ime_input.ensure_ime_hiragana_ready",
        lambda *_a, **_k: (True, "ime_hiragana_on"),
    )
    monkeypatch.setattr("core.os_ime_input._resolve_ime_target", lambda *_a, **_k: 22)
    monkeypatch.setattr("core.os_ime_input._keyboard_layout_is_non_japanese", lambda *_a, **_k: False)
    monkeypatch.setattr("core.os_ime_input._wait_for_ime_settle", lambda *_a, **_k: None)
    monkeypatch.setattr("core.os_ime_input.time.sleep", lambda _s: None)
    monkeypatch.setattr(
        "core.os_ime_input._send_vk",
        lambda vk: keys.append(int(vk)),
    )
    assert try_feed_os_ime("回答") is True
    assert keys[-1] == 0x20
    assert 0x0D not in keys
    assert keys.count(0x20) == 1


def test_ime_success_skips_dictionary_and_keeps_original(monkeypatch):
    from core.os_ime_input import inject_normal_text

    fed: list[str] = []
    pasted: list[str] = []
    applied: list[str] = []
    monkeypatch.setattr(
        "core.settings.settings_manager.get_language_code",
        lambda: "ja",
    )
    monkeypatch.setattr(
        "core.os_ime_input.try_feed_os_ime",
        lambda text: fed.append(text) or True,
    )
    monkeypatch.setattr("core.injector.inject_text", lambda text: pasted.append(text))
    monkeypatch.setattr(
        "core.dictionary.dictionary_manager.apply",
        lambda text: applied.append(text) or f"DICT:{text}",
    )
    src = "確認を行ってください"
    assert inject_normal_text(src) is True
    assert fed == [src]
    assert pasted == []
    assert applied == []

    fed.clear()
    src91 = "あ" * 91
    assert inject_normal_text(src91) is True
    assert fed == [src91]
    assert pasted == []
    assert applied == []


def test_ime_fallback_applies_dictionary_before_paste(monkeypatch):
    from core.os_ime_input import inject_normal_text

    pasted: list[str] = []
    monkeypatch.setattr(
        "core.settings.settings_manager.get_language_code",
        lambda: "ja",
    )
    monkeypatch.setattr("core.injector.inject_text", lambda text: pasted.append(text))
    monkeypatch.setattr(
        "core.dictionary.dictionary_manager.apply",
        lambda text: f"DICT:{text}",
    )

    long_text = "あ" * 92
    assert inject_normal_text(long_text) is False
    assert pasted == [f"DICT:{long_text}"]

    pasted.clear()
    monkeypatch.setattr(
        "core.os_ime_input.ensure_ime_hiragana_ready",
        lambda *_a, **_k: (False, "ime_open_unconfirmed"),
    )
    monkeypatch.setattr("core.os_ime_input.prepare_ime_romaji", lambda _t: "kaitou")
    monkeypatch.setattr("core.os_ime_input._wait_for_modifiers_released", lambda *_a, **_k: True)
    assert inject_normal_text("回答です") is False
    assert pasted == ["DICT:回答です"]


def test_spoken_slash_still_pastes_without_ime(monkeypatch):
    from core.os_ime_input import inject_normal_text

    pasted: list[str] = []
    fed: list[str] = []
    monkeypatch.setattr("core.injector.inject_text", lambda text: pasted.append(text))
    monkeypatch.setattr(
        "core.os_ime_input.try_feed_os_ime",
        lambda text: fed.append(text) or True,
    )
    assert inject_normal_text("すらっしゅ") is True
    assert fed == []
    assert pasted == ["/"]


def test_mixed_latin_japanese_pastes_latin_and_feeds_ime(monkeypatch):
    from core.os_ime_input import inject_normal_text, try_feed_os_ime

    sent: list[str] = []
    pasted: list[str] = []
    uncommitted: list[str] = []
    monkeypatch.setattr(
        "core.settings.settings_manager.get_language_code",
        lambda: "ja",
    )
    monkeypatch.setattr(
        "core.os_ime_input.send_romaji_then_space",
        lambda roma, **_k: sent.append(roma) or True,
    )
    monkeypatch.setattr("core.injector.inject_text", lambda text: pasted.append(text))
    monkeypatch.setattr("core.os_ime_input._paste_committed_text", lambda text: pasted.append(text) or True)
    monkeypatch.setattr(
        "core.os_ime_input.try_feed_os_ime_mixed_uncommitted",
        lambda text: uncommitted.append(text) or True,
    )
    monkeypatch.setattr(
        "core.os_ime_input.ensure_ime_hiragana_ready",
        lambda *_a, **_k: (True, "ime_hiragana_on"),
    )
    monkeypatch.setattr("core.os_ime_input._wait_for_modifiers_released", lambda *_a, **_k: True)
    monkeypatch.setattr("core.os_ime_input._modifiers_released", lambda: True)
    monkeypatch.setattr("core.os_ime_input._resolve_ime_target", lambda *_a, **_k: 22)
    monkeypatch.setattr("core.os_ime_input._keyboard_layout_is_non_japanese", lambda *_a, **_k: False)

    assert try_feed_os_ime("APIを確認します") is True
    assert uncommitted == ["APIを確認します"]
    assert pasted == []
    assert sent == []

    uncommitted.clear()
    sent.clear()
    pasted.clear()
    monkeypatch.setattr(
        "core.dictionary.dictionary_manager.apply",
        lambda text: f"DICT:{text}",
    )
    assert inject_normal_text("Pythonで書きます") is True
    assert uncommitted == ["Pythonで書きます"]
    assert pasted == []
    assert "DICT:" not in "".join(pasted)

    uncommitted.clear()
    sent.clear()
    pasted.clear()
    assert try_feed_os_ime("Hello Worldをテストする") is True
    assert uncommitted == ["Hello Worldをテストする"]
    assert pasted == []

    uncommitted.clear()
    sent.clear()
    pasted.clear()
    assert try_feed_os_ime("hello です") is True
    assert uncommitted == []
    assert pasted == ["hello", " "]
    assert sent and sent[0].isascii()


def test_mixed_latin_unprepared_falls_back_without_partial_insert(monkeypatch):
    from core.os_ime_input import inject_normal_text

    sent: list[str] = []
    pasted: list[str] = []
    monkeypatch.setattr(
        "core.settings.settings_manager.get_language_code",
        lambda: "ja",
    )
    monkeypatch.setattr(
        "core.os_ime_input.send_romaji_then_space",
        lambda roma, **_k: sent.append(roma) or True,
    )
    monkeypatch.setattr("core.injector.inject_text", lambda text: pasted.append(text))
    monkeypatch.setattr(
        "core.dictionary.dictionary_manager.apply",
        lambda text: f"DICT:{text}",
    )
    monkeypatch.setattr(
        "core.os_ime_input.try_feed_os_ime_mixed_uncommitted",
        lambda _t: False,
    )
    monkeypatch.setattr("core.os_ime_input.prepare_mixed_ime_segments", lambda _t: None)
    assert inject_normal_text("APIを確認します") is False
    assert sent == []
    assert pasted == ["DICT:APIを確認します"]


def test_non_japanese_text_and_mode_skip_ime(monkeypatch):
    from core.os_ime_input import inject_normal_text, try_feed_os_ime

    fed: list[str] = []
    pasted: list[str] = []
    monkeypatch.setattr("core.injector.inject_text", lambda text: pasted.append(text))
    monkeypatch.setattr(
        "core.dictionary.dictionary_manager.apply",
        lambda text: f"DICT:{text}",
    )
    monkeypatch.setattr(
        "core.settings.settings_manager.get_language_code",
        lambda: "ja",
    )
    assert inject_normal_text("hello world") is False
    assert pasted == ["DICT:hello world"]

    pasted.clear()
    monkeypatch.setattr(
        "core.settings.settings_manager.get_language_code",
        lambda: "en",
    )
    monkeypatch.setattr(
        "core.os_ime_input.ensure_ime_hiragana_ready",
        lambda *_a, **_k: fed.append("ready") or (True, "ime_hiragana_on"),
    )
    assert try_feed_os_ime("回答です") is False
    assert inject_normal_text("回答です") is False
    assert fed == []
    assert pasted == ["DICT:回答です"]
