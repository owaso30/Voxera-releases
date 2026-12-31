from unittest.mock import MagicMock

from core.engine_pipeline import process_with_selection
from core.pipeline_latency import PipelineLatency


def test_selection_edit_runs_proofread_then_dictionary_then_llm(monkeypatch):
    order: list[str] = []

    def fake_proofread(*_a, **_k):
        order.append("proofread")
        return "do it", True

    def fake_dict(text):
        order.append("dictionary")
        return text

    def fake_apply(text, instruction):
        order.append("llm_edit")
        return f"{text}|{instruction}"

    monkeypatch.setattr(
        "core.engine_pipeline.transcribed_text_after_proofread",
        fake_proofread,
    )
    monkeypatch.setattr(
        "core.engine_pipeline.dictionary_manager.apply",
        fake_dict,
    )
    monkeypatch.setattr(
        "core.engine_pipeline.license_manager.get_feature",
        lambda key: True,
    )
    monkeypatch.setattr(
        "core.engine_pipeline.license_manager.can_use_words",
        lambda _n: True,
    )
    monkeypatch.setattr(
        "core.engine_pipeline.license_manager.record_usage_words",
        lambda _n: None,
    )
    monkeypatch.setattr(
        "core.engine_pipeline.custom_instructions_manager.apply_instructions",
        fake_apply,
    )
    monkeypatch.setattr(
        "core.engine_pipeline.settings_manager.get",
        lambda *_a, **_k: None,
    )
    monkeypatch.setattr(
        "core.engine_pipeline.settings_manager.get_language_code",
        lambda: "en",
    )
    monkeypatch.setattr(
        "core.engine_pipeline.multilingual_hub_enabled",
        lambda: False,
    )
    monkeypatch.setattr(
        "core.engine_pipeline.count_words",
        lambda *_a, **_k: 1,
    )

    history = MagicMock()
    latency = PipelineLatency("selection")
    processed, hub_ok, quota_ok = process_with_selection(
        "do it",
        "SELECTED",
        history,
        inject=False,
        proofread_text="do it",
        latency=latency,
    )
    assert quota_ok is True
    assert hub_ok is True
    assert processed == "SELECTED|do it"
    assert order == ["proofread", "dictionary", "llm_edit"]
    history.add_instruction.assert_not_called()


def _stub_normal_pipeline(monkeypatch, *, text: str) -> None:
    monkeypatch.setattr(
        "core.engine_pipeline.transcribed_text_after_proofread",
        lambda *_a, **_k: (text, True),
    )
    monkeypatch.setattr(
        "core.engine_pipeline.license_manager.get_feature",
        lambda _key: False,
    )
    monkeypatch.setattr(
        "core.engine_pipeline.license_manager.can_use_words",
        lambda _n: True,
    )
    monkeypatch.setattr(
        "core.engine_pipeline.license_manager.record_usage_words",
        lambda _n: None,
    )
    monkeypatch.setattr(
        "core.engine_pipeline.settings_manager.get",
        lambda *_a, **_k: None,
    )
    monkeypatch.setattr(
        "core.engine_pipeline.settings_manager.get_language_code",
        lambda: "ja",
    )
    monkeypatch.setattr(
        "core.engine_pipeline.count_words",
        lambda *_a, **_k: 1,
    )
    monkeypatch.setattr(
        "core.settings.settings_manager.get_language_code",
        lambda: "ja",
    )


def test_normal_input_ime_success_sends_pre_dictionary_text(monkeypatch):
    from core.engine_pipeline import process_normal_input

    src = "確認を行ってください"
    fed: list[str] = []
    applied: list[str] = []
    pasted: list[str] = []
    _stub_normal_pipeline(monkeypatch, text=src)
    monkeypatch.setattr(
        "core.os_ime_input.try_feed_os_ime",
        lambda text: fed.append(text) or True,
    )
    monkeypatch.setattr("core.injector.inject_text", lambda text: pasted.append(text))
    monkeypatch.setattr(
        "core.dictionary.dictionary_manager.apply",
        lambda text: applied.append(text) or f"DICT:{text}",
    )
    monkeypatch.setattr(
        "core.engine_pipeline.dictionary_manager.apply",
        lambda text: applied.append(text) or f"DICT:{text}",
    )

    history = MagicMock()
    processed, hub_ok, quota_ok = process_normal_input(
        src,
        history,
        inject=True,
        proofread_text=src,
    )
    assert quota_ok is True
    assert hub_ok is True
    assert processed == src
    assert fed == [src]
    assert pasted == []
    assert applied == []
    history.add_transcription.assert_called_once()
    assert history.add_transcription.call_args.kwargs["output_text"] == src


def test_normal_input_ime_fallback_applies_dictionary(monkeypatch):
    from core.engine_pipeline import process_normal_input

    src = "あ" * 92
    fed: list[str] = []
    pasted: list[str] = []
    _stub_normal_pipeline(monkeypatch, text=src)
    monkeypatch.setattr(
        "core.os_ime_input.try_feed_os_ime",
        lambda text: fed.append(text) or False,
    )
    monkeypatch.setattr("core.injector.inject_text", lambda text: pasted.append(text))
    monkeypatch.setattr(
        "core.dictionary.dictionary_manager.apply",
        lambda text: f"DICT:{text}",
    )
    monkeypatch.setattr(
        "core.engine_pipeline.dictionary_manager.apply",
        lambda text: f"DICT:{text}",
    )

    history = MagicMock()
    processed, _hub_ok, quota_ok = process_normal_input(
        src,
        history,
        inject=True,
        proofread_text=src,
    )
    assert quota_ok is True
    assert processed == src
    assert fed == [src]
    assert pasted == [f"DICT:{src}"]
    assert history.add_transcription.call_args.kwargs["output_text"] == f"DICT:{src}"


def test_force_paste_skips_ime_and_records_dictionary_text(monkeypatch):
    from core.engine_pipeline import process_normal_input

    src = "確認を行ってください"
    fed: list[str] = []
    pasted: list[str] = []
    _stub_normal_pipeline(monkeypatch, text=src)
    monkeypatch.setattr(
        "core.os_ime_input.try_feed_os_ime",
        lambda text: fed.append(text) or True,
    )
    monkeypatch.setattr("core.injector.inject_text", lambda text: pasted.append(text))
    monkeypatch.setattr(
        "core.engine_pipeline.dictionary_manager.apply",
        lambda text: f"DICT:{text}",
    )

    history = MagicMock()
    processed, _hub_ok, quota_ok = process_normal_input(
        src,
        history,
        inject=True,
        proofread_text=src,
        force_paste=True,
    )
    assert quota_ok is True
    assert processed == src
    assert fed == []
    assert pasted == [f"DICT:{src}"]
    assert history.add_transcription.call_args.kwargs["output_text"] == f"DICT:{src}"
