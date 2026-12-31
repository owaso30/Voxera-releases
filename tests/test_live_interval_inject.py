"""ライブ逐次注入の接続部重複除去。"""
from core.live_interval_inject import strip_repeated_live_prefix


def test_sentence_tail_repeated_at_next_head_is_removed():
    prev = "本日は会議の内容を整理します。"
    incoming = "会議の内容を整理します。まず前回の決定事項を確認します。"
    assert strip_repeated_live_prefix(prev, incoming) == "まず前回の決定事項を確認します。"


def test_phrase_overlap_without_sentence_end_on_previous():
    prev = "担当と期限をはっきりさせて"
    incoming = "担当と期限をはっきりさせて、関係者へ共有してください。"
    assert (
        strip_repeated_live_prefix(prev, incoming)
        == "関係者へ共有してください。"
    )


def test_punctuation_and_space_differences_still_deduped():
    prev = "資料を前日までに送付します"
    incoming = "資料を前日までに送付します。 質問があれば知らせてください。"
    assert (
        strip_repeated_live_prefix(prev, incoming)
        == "質問があれば知らせてください。"
    )
    prev2 = "確認します。"
    incoming2 = "確認します、次の作業に移ります。"
    assert strip_repeated_live_prefix(prev2, incoming2) == "次の作業に移ります。"


def test_non_overlapping_join_is_unchanged():
    prev = "本日は会議の内容を整理します。"
    incoming = "まず前回の決定事項を確認します。"
    assert strip_repeated_live_prefix(prev, incoming) == incoming


def test_short_particle_overlap_is_not_stripped():
    assert strip_repeated_live_prefix("今日は", "はい、そうです。") == "はい、そうです。"
    assert strip_repeated_live_prefix("資料の確認", "のちほど送ります。") == "のちほど送ります。"
    assert strip_repeated_live_prefix("これを", "を持ってきてください。") == "を持ってきてください。"


def test_fully_already_emitted_resend_becomes_empty():
    prev = "本日は会議の内容を整理します。まず前回の決定事項を確認します。"
    incoming = "まず前回の決定事項を確認します。"
    assert strip_repeated_live_prefix(prev, incoming) == ""
    assert strip_repeated_live_prefix(prev, prev) == ""


def test_full_previous_window_resent_keeps_only_new_tail():
    prev = "本日は会議の内容を整理します。まず前回の決定事項を確認します。"
    incoming = "本日は会議の内容を整理します。まず前回の決定事項を確認します。担当を決めます。"
    assert strip_repeated_live_prefix(prev, incoming) == "担当を決めます。"


def test_segment_cut_uses_end_time_not_char_ratio():
    from core.live_interval_inject import consume_samples_for_segment_cut

    voice = "全体が軽く湿るくらいにスプレーしてください。スプレーを取るときは同じ箇所に。"
    cut = voice.index("。") + 1
    segments = [
        {"start": 0.0, "end": 4.2, "text": "全体が軽く湿るくらいにスプレーしてください。"},
        {"start": 4.4, "end": 7.0, "text": "スプレーを取るときは同じ箇所に。"},
    ]
    window = 7 * 16000
    samples, reason = consume_samples_for_segment_cut(voice, cut, segments, 16000, window)
    ratio = int(window * (cut / len(voice)))
    assert reason == "segment_end"
    assert samples == int(round(4.4 * 16000))
    assert samples != ratio


def test_segment_cut_holds_when_sentence_splits_inside_segment():
    from core.live_interval_inject import consume_samples_for_segment_cut

    voice = "スプレーしてください。シワや匂いがあるときは多めにスプレーしてください。"
    cut = voice.index("。") + 1
    segments = [
        {
            "start": 0.0,
            "end": 6.0,
            "text": "スプレーしてください。シワや匂いがあるときは多めにスプレーしてください。",
        }
    ]
    samples, reason = consume_samples_for_segment_cut(voice, cut, segments, 16000, 96000)
    assert samples is None
    assert reason == "cut_inside_segment"


def test_segment_cut_holds_without_segments():
    from core.live_interval_inject import consume_samples_for_segment_cut

    samples, reason = consume_samples_for_segment_cut(
        "確認します。次へ進みます。",
        6,
        [],
        16000,
        32000,
    )
    assert samples is None
    assert reason == "no_segments"


def test_live_diag_omits_body_by_default(monkeypatch, caplog):
    import logging

    from core.live_interval_inject import _live_diag, begin_live_diag_session

    monkeypatch.delenv("VOXERA_LIVE_DIAG_BODY", raising=False)
    begin_live_diag_session("abc123")
    with caplog.at_level(logging.WARNING):
        _live_diag("hold", voice="スプレーしてください。", reason="no_segments")
    joined = " ".join(r.message for r in caplog.records)
    assert "スプレー" not in joined
    assert "voice_len=" in joined


def test_live_json_fallback_holds_audio(monkeypatch):
    import threading

    import numpy as np

    from core.live_interval_inject import LiveIntervalInjector
    from core.transcriber import LiveTranscript

    class _Rec:
        sample_rate = 16000
        lock = threading.Lock()
        is_recording = True

        def __init__(self) -> None:
            self.buf = np.ones(16000 * 2, dtype=np.float32) * 0.2

        def total_buffer_samples(self) -> int:
            return int(self.buf.size)

        def copy_prefix_samples(self, n: int):
            return self.buf[:n].copy()

        def pop_prefix_samples(self, n: int):
            out = self.buf[:n].copy()
            self.buf = self.buf[n:]
            return out

    class _Tr:
        def transcribe_live(self, audio, screen_context_words=None):
            return LiveTranscript(
                text="スプレーしてください。次の文です。",
                segments=[],
                response_format="json",
            )

        def transcribe(self, audio, screen_context_words=None):
            return "スプレーしてください。次の文です。"

    rec = _Rec()
    inj = LiveIntervalInjector(
        rec,  # type: ignore[arg-type]
        _Tr(),  # type: ignore[arg-type]
        interval_sec=1.0,
        max_window_sec=2.0,
        screen_words=[],
    )
    inj._interval_samples = 16000
    inj._max_window_samples = 32000
    inj.start()
    import time

    time.sleep(0.35)
    inj.request_stop()
    rec.is_recording = False
    inj.join_worker(timeout=2.0)
    assert rec.buf.size == 32000
    assert inj.had_emissions is False


def test_transcribe_live_falls_back_to_json(monkeypatch):
    import numpy as np

    from core.transcriber import Transcriber

    calls: list[str] = []

    class _Client:
        class audio:
            class transcriptions:
                @staticmethod
                def create(**kwargs):
                    fmt = kwargs.get("response_format")
                    calls.append(str(fmt))
                    if fmt == "verbose_json":
                        raise RuntimeError("verbose unsupported")
                    return {"text": "こんにちは"}

    tr = Transcriber(api_key=None, language="ja")
    tr.client = _Client()  # type: ignore[assignment]
    monkeypatch.setattr(tr, "_encode_audio", lambda _a: b"flac")
    monkeypatch.setattr(tr, "_audio_file_info", lambda: ("audio.flac", "audio/flac"))
    monkeypatch.setattr(tr, "_full_whisper_prompt", lambda *_a, **_k: "用語")
    monkeypatch.setattr(
        "core.retry.call_with_retry",
        lambda fn, **kwargs: fn(
            **{k: v for k, v in kwargs.items() if k not in ("max_retries", "base_delay")}
        ),
    )
    audio = np.zeros(1600, dtype=np.float32)
    result = tr.transcribe_live(audio)
    assert result.response_format == "json"
    assert result.text == "こんにちは"
    assert result.segments == []
    assert "verbose_json" in calls
    assert calls[-1] == "json"


def test_transcribe_live_reads_verbose_segments(monkeypatch):
    import numpy as np

    from core.transcriber import Transcriber

    class _Seg:
        start = 0.0
        end = 1.5
        text = "こんにちは。"

    class _Resp:
        text = "こんにちは。"
        segments = [_Seg()]

    class _Client:
        class audio:
            class transcriptions:
                @staticmethod
                def create(**kwargs):
                    assert kwargs.get("response_format") == "verbose_json"
                    return _Resp()

    tr = Transcriber(api_key=None, language="ja")
    tr.client = _Client()  # type: ignore[assignment]
    monkeypatch.setattr(tr, "_encode_audio", lambda _a: b"flac")
    monkeypatch.setattr(tr, "_audio_file_info", lambda: ("audio.flac", "audio/flac"))
    monkeypatch.setattr(tr, "_full_whisper_prompt", lambda *_a, **_k: "")
    monkeypatch.setattr(
        "core.retry.call_with_retry",
        lambda fn, **kwargs: fn(
            **{k: v for k, v in kwargs.items() if k not in ("max_retries", "base_delay")}
        ),
    )
    result = tr.transcribe_live(np.zeros(1600, dtype=np.float32))
    assert result.response_format == "verbose_json"
    assert result.segments[0]["end"] == 1.5
    assert result.text == "こんにちは。"
