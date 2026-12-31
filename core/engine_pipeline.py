"""録音停止後の転写・校正・辞書・選択編集・注入パイプライン。"""
from __future__ import annotations

import logging
import re

import numpy as np

from core.audio import AudioRecorder
from core.custom_instructions import custom_instructions_manager
from core.dictionary import dictionary_manager
from core.engine_float import FloatUiBridge
from core.engine_parallel import run_parallel
from core.i18n import tr
from core.injector import execute_actions, replace_selected_text
from core.license import license_manager
from core.live_interval_inject import LiveIntervalInjector, strip_repeated_live_prefix
from core.pipeline_latency import PipelineLatency
from core.proofreader import (
    proofread_adds_ungrounded_insertions,
    proofread_looks_like_assistant_refusal,
    proofread_too_divergent_from_transcript,
    text_proofreader,
)
from core.router import process_router
from core.screen_context import get_screen_context_words
from core.settings import settings_manager
from core.transcript_hallucination import looks_like_ja_explainer_hallucination
from core.transcriber import Transcriber
from core.word_count import count_words
from core.history import HistoryManager

logger = logging.getLogger(__name__)

# 選択テキストに対する音声操作指示の録音は、転写に回す音声を先頭からこの秒数に制限する。
MAX_SELECTION_INSTRUCTION_AUDIO_SEC = 15.0


def selection_instruction_audio_should_cap(
    saved_had_selected: bool,
    saved_selected: str | None,
    live_injector: LiveIntervalInjector | None,
) -> bool:
    """ライブ貼り付け中でなく、録音開始時に選択が取れていた場合のみ True（停止時の再取得は偽陽性のため使わない）。"""
    if live_injector is not None:
        return False
    return bool(
        saved_had_selected and saved_selected and str(saved_selected).strip(),
    )


def extract_context_words(selected_text: str | None = None) -> list[str]:
    screen_words: list[str] = []
    if license_manager.get_feature("screen_context"):
        try:
            screen_words = get_screen_context_words()
        except Exception as e:
            logger.debug("Screen context: %s", e)

    if selected_text and selected_text.strip():
        jp = re.findall(r"[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]{2,}", selected_text)
        en = re.findall(r"[a-zA-Z0-9_\-]{2,}", selected_text)
        screen_words = list(set(screen_words + jp + en))

    try:
        from core.stt_prompt_hints import merge_prompt_hint_words

        return merge_prompt_hint_words(screen_words)
    except Exception:
        return screen_words


def multilingual_hub_enabled() -> bool:
    return bool(settings_manager.get("multilingual_hub_enabled", False))


def use_multilingual_hub_insert(
    saved_had_selected: bool,
    saved_selected: str | None,
) -> bool:
    """カーソル挿入（テキスト未選択）時のみ転写→多言語ハブを適用。"""
    if not multilingual_hub_enabled():
        return False
    if saved_had_selected and saved_selected and saved_selected.strip():
        return False
    return True


def maybe_retry_asr_if_ja_explainer_hallucination(
    audio_data: np.ndarray,
    transcriber: Transcriber,
    voice_input: str,
    proofread_text: str | None,
) -> tuple[str, str | None]:
    """日本語で比較質問に続く説明文のような幻覚が出たら、辞書なしの最小 prompt で再転写する。"""
    if settings_manager.get_language_code() != "ja":
        return voice_input, proofread_text
    if not (voice_input or "").strip():
        return voice_input, proofread_text
    if not looks_like_ja_explainer_hallucination(voice_input):
        return voice_input, proofread_text
    alt = transcriber.transcribe(
        audio_data,
        screen_context_words=None,
        bias_only_prompt=True,
    )
    if not (alt or "").strip():
        return voice_input, proofread_text
    alt = alt.strip()
    if not looks_like_ja_explainer_hallucination(alt):
        logger.info("ASR retry (bias-only prompt): replaced explainer-like hallucination")
        return alt, None
    if len(alt) < len(voice_input) * 0.85:
        logger.info("ASR retry (bias-only prompt): using shorter transcript")
        return alt, None
    alt2 = transcriber.transcribe(
        audio_data,
        screen_context_words=None,
        empty_prompt=True,
    )
    if not (alt2 or "").strip():
        return voice_input, proofread_text
    alt2 = alt2.strip()
    if not looks_like_ja_explainer_hallucination(alt2):
        logger.info("ASR retry (empty prompt): replaced explainer-like hallucination")
        return alt2, None
    if len(alt2) < min(len(voice_input), len(alt)) * 0.9:
        logger.info("ASR retry (empty prompt): using shorter transcript")
        return alt2, None
    return voice_input, proofread_text


def transcribed_text_after_proofread(
    voice_input: str,
    proofread_text: str | None,
    *,
    use_multilingual_hub: bool = False,
    use_llm_proofread: bool = True,
) -> tuple[str, bool]:
    """(本文, 成功)。多言語ハブ失敗時のみ成功が False。"""
    if use_multilingual_hub:
        from core.multilingual_hub import compose_output

        polished = text_proofreader.polish_local_only(voice_input)
        return compose_output(polished)

    # 通常のカーソル挿入: 既定はローカルのみ（use_llm_proofread=False）。選択編集は LLM 校正あり。
    if use_llm_proofread and proofread_text:
        if proofread_looks_like_assistant_refusal(voice_input, proofread_text):
            logger.warning(
                "Pipeline proofread discarded (assistant-style refusal)",
            )
            return text_proofreader.apply_post_pipeline(voice_input), True
        if proofread_too_divergent_from_transcript(voice_input, proofread_text):
            logger.warning(
                "Pipeline proofread discarded (divergent from transcript)",
            )
            return text_proofreader.apply_post_pipeline(voice_input), True
        if proofread_adds_ungrounded_insertions(voice_input, proofread_text):
            logger.warning(
                "Pipeline proofread discarded (unsupported insertions); using raw transcript",
            )
            return text_proofreader.apply_post_pipeline(voice_input), True
        return text_proofreader.apply_post_pipeline(proofread_text), True
    if not use_llm_proofread:
        return text_proofreader.polish_local_only(voice_input), True
    return text_proofreader.proofread(voice_input), True


def _latency_mode(
    *,
    has_selection: bool,
    use_hub: bool,
    live_injector: LiveIntervalInjector | None,
) -> str:
    if live_injector is not None:
        return "live"
    if has_selection:
        return "selection"
    if use_hub:
        return "hub"
    return "insert"


def process_with_selection(
    voice_input: str,
    selected_text: str,
    history_manager: HistoryManager,
    *,
    inject: bool = True,
    proofread_text: str | None = None,
    use_multilingual_hub: bool = False,
    use_llm_proofread: bool = True,
    latency: PipelineLatency | None = None,
) -> tuple[str, bool, bool]:
    """選択編集。Worker 校正結果の確定 → 辞書 → LLM 指示の順はデータ依存で直列。

    音声指示文の校正結果が確定するまで LLM 編集の入力が決まらないため、
    Worker 校正と LLM 指示は並列化しない。接続は各クライアントが再利用する。
    """
    if latency is not None:
        with latency.span("proofread"):
            instruction, hub_ok = transcribed_text_after_proofread(
                voice_input,
                proofread_text,
                use_multilingual_hub=use_multilingual_hub,
                use_llm_proofread=use_llm_proofread,
            )
        with latency.span("dictionary"):
            instruction = dictionary_manager.apply(instruction)
    else:
        instruction, hub_ok = transcribed_text_after_proofread(
            voice_input,
            proofread_text,
            use_multilingual_hub=use_multilingual_hub,
            use_llm_proofread=use_llm_proofread,
        )
        instruction = dictionary_manager.apply(instruction)

    def _llm_edit() -> tuple[str, bool]:
        local_hub_ok = hub_ok
        if license_manager.get_feature("custom_instructions"):
            processed_local = custom_instructions_manager.apply_instructions(
                selected_text, instruction,
            )
        else:
            processed_local = selected_text

        selected_instruction = settings_manager.get("selected_custom_instruction", None)
        if (
            selected_instruction
            and license_manager.get_feature("custom_instructions")
        ):
            processed_local = custom_instructions_manager.apply_instructions(
                processed_local, selected_instruction,
            )

        if multilingual_hub_enabled():
            from core.multilingual_hub import compose_output

            processed_local, lang_ok = compose_output(processed_local, rewrite=True)
            local_hub_ok = lang_ok
        return processed_local, local_hub_ok

    if latency is not None:
        with latency.span("llm_edit"):
            processed, hub_ok = _llm_edit()
    else:
        processed, hub_ok = _llm_edit()

    _wl = settings_manager.get_language_code()
    bill = count_words(selected_text, language=_wl) + count_words(processed, language=_wl)
    if not license_manager.can_use_words(bill):
        return processed, hub_ok, False
    license_manager.record_usage_words(bill)

    if inject:
        if latency is not None:
            with latency.span("inject"):
                replace_selected_text(processed, selected_text)
                history_manager.add_instruction(
                    selected_text=selected_text,
                    voice_input=voice_input,
                    output_text=processed,
                )
        else:
            replace_selected_text(processed, selected_text)
            history_manager.add_instruction(
                selected_text=selected_text,
                voice_input=voice_input,
                output_text=processed,
            )
    return processed, hub_ok, True


def process_normal_input(
    voice_input: str,
    history_manager: HistoryManager,
    *,
    inject: bool = True,
    proofread_text: str | None = None,
    use_multilingual_hub: bool = False,
    use_llm_proofread: bool = True,
    latency: PipelineLatency | None = None,
    force_paste: bool = False,
) -> tuple[str, bool, bool]:
    if latency is not None:
        with latency.span("proofread"):
            text, hub_ok = transcribed_text_after_proofread(
                voice_input,
                proofread_text,
                use_multilingual_hub=use_multilingual_hub,
                use_llm_proofread=use_llm_proofread,
            )
        # 辞書は IME フォールバック時だけ注入側で適用する。
    else:
        text, hub_ok = transcribed_text_after_proofread(
            voice_input,
            proofread_text,
            use_multilingual_hub=use_multilingual_hub,
            use_llm_proofread=use_llm_proofread,
        )
    from core.spoken_literals import log_literal_stage

    log_literal_stage("stt", voice_input)
    log_literal_stage("proofread", text)

    def _llm_and_route() -> tuple[str, list[dict], bool]:
        local_text = text
        local_hub_ok = hub_ok
        selected_instruction = settings_manager.get("selected_custom_instruction", None)
        if license_manager.get_feature("custom_instructions"):
            local_text = custom_instructions_manager.apply_instructions(
                local_text, selected_instruction,
            )
            log_literal_stage("instructions", local_text)

        if license_manager.get_feature("special_commands"):
            actions_local, router_text = process_router(local_text)
        else:
            actions_local, router_text = ([{"type": "text", "content": local_text}], local_text)

        output_parts: list[str] = []
        for action in actions_local:
            if action["type"] == "text":
                output_parts.append(action["content"])
            elif action["type"] == "command" and action.get("key") == "enter":
                output_parts.append("\n")
        output_text_local = "".join(output_parts) or router_text
        if not (output_text_local or "").strip():
            if (local_text or "").strip():
                output_text_local = local_text
                actions_local = [{"type": "text", "content": output_text_local}]
            elif (voice_input or "").strip():
                output_text_local = voice_input.strip()
                actions_local = [{"type": "text", "content": output_text_local}]
        return output_text_local, actions_local, local_hub_ok

    if latency is not None:
        with latency.span("llm_edit"):
            output_text, actions, hub_ok = _llm_and_route()
    else:
        output_text, actions, hub_ok = _llm_and_route()

    bill = count_words(output_text, language=settings_manager.get_language_code())
    if not license_manager.can_use_words(bill):
        return output_text, hub_ok, False
    license_manager.record_usage_words(bill)

    if inject:
        def _inject_now() -> None:
            history_text = _inject_normal_actions(
                actions, output_text, force_paste=force_paste,
            )
            history_manager.add_transcription(
                voice_input=voice_input, output_text=history_text,
            )

        if latency is not None:
            with latency.span("inject"):
                _inject_now()
        else:
            _inject_now()
    return output_text, hub_ok, True


def _inject_normal_actions(
    actions: list[dict],
    output_text: str,
    *,
    force_paste: bool = False,
) -> str:
    """通常入力は OS IME を優先し、IME が働かないときだけ辞書を適用して貼り付ける。

    戻り値は履歴に残す注入後テキスト。
    """
    from core.spoken_literals import needs_literal_paste, repair_spoken_literals

    output_text = repair_spoken_literals(output_text or "")
    actions = [
        (
            {**action, "content": repair_spoken_literals(action.get("content") or "")}
            if action.get("type") == "text"
            else action
        )
        for action in actions
    ]
    has_non_text = any(a.get("type") != "text" for a in actions)
    if has_non_text:
        patched: list[dict] = []
        for action in actions:
            if action.get("type") == "text":
                patched.append(
                    {
                        **action,
                        "content": dictionary_manager.apply(action.get("content") or ""),
                    }
                )
            else:
                patched.append(action)
        execute_actions(patched)
        return dictionary_manager.apply(output_text) or output_text
    from core.dictionary import spoken_slash_symbol
    from core.injector import inject_text
    from core.os_ime_input import inject_normal_text
    from core.spoken_literals import spoken_at_symbol

    slash = spoken_slash_symbol(output_text or "")
    if slash:
        inject_text(slash)
        return slash
    alone_at = spoken_at_symbol(output_text or "")
    if alone_at:
        inject_text(alone_at)
        return alone_at
    action_text = "".join(
        str(action.get("content") or "")
        for action in actions
        if action.get("type") == "text"
    )
    if (
        force_paste
        or needs_literal_paste(output_text or "")
        or needs_literal_paste(action_text)
        or "@" in (output_text or "")
        or "@" in action_text
    ):
        pasted = dictionary_manager.apply(output_text) or output_text
        from core.spoken_literals import log_literal_stage

        log_literal_stage("dictionary", pasted)
        inject_text(pasted)
        return pasted
    used_ime = inject_normal_text(output_text)
    if used_ime:
        return output_text
    return dictionary_manager.apply(output_text) or output_text


def finalize_voice_pipeline(
    voice_input: str,
    proofread_text: str | None,
    history_manager: HistoryManager,
    ui: FloatUiBridge,
    *,
    saved_selected: str | None,
    saved_had_selected: bool,
    latency: PipelineLatency | None = None,
    force_paste: bool = False,
) -> bool:
    """転写済みテキストからライセンス確認・注入まで。戻り値 True は警告表示済み。"""
    if not (voice_input or "").strip():
        logger.warning("No text transcribed")
        ui.show_warning(tr("notify.transcribe_fail"))
        return True

    # 停止時の get_selected_text は未選択でも偽陽性になり得るため使わない（開始時の取得のみ）。
    if saved_had_selected and saved_selected and saved_selected.strip():
        selected_text = saved_selected
    else:
        selected_text = None

    hub = use_multilingual_hub_insert(saved_had_selected, saved_selected)

    if selected_text:
        if not license_manager.get_feature("selection_edit"):
            ui.show_warning(tr("license.feature_locked"))
            return True

        _, hub_ok, quota_ok = process_with_selection(
            voice_input, selected_text, history_manager,
            inject=True,
            proofread_text=proofread_text,
            use_multilingual_hub=False,
            use_llm_proofread=True,
            latency=latency,
        )
        if not quota_ok:
            limit = license_manager.words_limit
            ui.show_warning(tr("license.words_exceeded", limit=f"{limit:,}"))
            return True
    else:
        # auto_proofread は廃止（常にローカル後処理のみ。サーバー校正は選択編集パイプラインのみ）
        use_llm = False
        _, hub_ok, quota_ok = process_normal_input(
            voice_input, history_manager,
            inject=True,
            proofread_text=proofread_text,
            use_multilingual_hub=hub,
            use_llm_proofread=use_llm,
            latency=latency,
            force_paste=force_paste,
        )
        if not quota_ok:
            limit = license_manager.words_limit
            ui.show_warning(tr("license.words_exceeded", limit=f"{limit:,}"))
            return True

    if not hub_ok:
        ui.show_warning(tr("notify.multilingual_hub_fail"))

    return False


def execute_recording_stop_pipeline(
    audio_recorder: AudioRecorder,
    transcriber: Transcriber,
    history_manager: HistoryManager,
    ui: FloatUiBridge,
    *,
    saved_selected: str | None,
    saved_had_selected: bool,
    live_injector: LiveIntervalInjector | None = None,
    force_paste: bool = False,
) -> bool:
    has_selection = bool(
        saved_had_selected and saved_selected and saved_selected.strip(),
    )
    use_hub_preview = use_multilingual_hub_insert(saved_had_selected, saved_selected)
    latency = PipelineLatency(
        _latency_mode(
            has_selection=has_selection,
            use_hub=use_hub_preview,
            live_injector=live_injector,
        ),
    )
    try:
        had_live_emissions = False
        with latency.span("record_stop"):
            if live_injector is not None:
                # request_stop を先に（残り音声をライブスレッドが何度も転写してブロックしない）
                live_injector.request_stop()
                audio_recorder.end_recording_input()
                live_injector.join_worker(timeout=120.0)
                had_live_emissions = live_injector.had_emissions

            audio_data = audio_recorder.stop_recording()
            if live_injector is not None:
                try:
                    from core.live_interval_inject import _live_diag

                    _live_diag(
                        "stop_remain",
                        remain=int(len(audio_data)),
                        emitted=int(had_live_emissions),
                        emitted_len=len(live_injector.emitted_text or ""),
                    )
                except Exception:
                    pass

        if len(audio_data) == 0:
            if had_live_emissions:
                return False
            logger.warning("No audio to transcribe")
            ui.show_warning(tr("notify.no_audio"))
            return True

        with latency.span("vad_trim"):
            if selection_instruction_audio_should_cap(
                saved_had_selected, saved_selected, live_injector,
            ):
                cap = int(MAX_SELECTION_INSTRUCTION_AUDIO_SEC * audio_recorder.sample_rate)
                if len(audio_data) > cap:
                    audio_data = np.asarray(audio_data[:cap], dtype=np.float32, copy=True)

            parallel = run_parallel(
                {
                    "vad": lambda: AudioRecorder.has_voice_activity(
                        audio_data, audio_recorder.sample_rate,
                    ),
                    "ctx": lambda: extract_context_words(saved_selected),
                },
                timeout_sec=30.0,
            )
            has_voice = bool(parallel["vad"])
            screen_words = list(parallel["ctx"] or [])

        if not has_voice:
            if had_live_emissions:
                return False
            logger.info("No voice activity detected, skipping API call")
            ui.show_warning(tr("notify.no_voice"))
            return True

        use_hub = use_hub_preview
        skip_pipeline_proofread = not use_hub and not has_selection
        with latency.span("stt"):
            if use_hub:
                voice_input = transcriber.transcribe(
                    audio_data, screen_context_words=screen_words,
                )
                proofread_text = None
            elif skip_pipeline_proofread:
                # パイプライン Worker（/v1/pipeline）を経由しない＝標準転写のみで往復が短い
                voice_input = transcriber.transcribe(
                    audio_data, screen_context_words=screen_words,
                )
                proofread_text = None
            else:
                voice_input, proofread_text = transcriber.transcribe_pipeline(
                    audio_data,
                    screen_context_words=screen_words,
                    skip_pipeline_proofread=False,
                )
                if not voice_input:
                    voice_input = transcriber.transcribe(
                        audio_data, screen_context_words=screen_words,
                    )
                    proofread_text = None

            voice_input, proofread_text = maybe_retry_asr_if_ja_explainer_hallucination(
                audio_data, transcriber, voice_input, proofread_text,
            )

        if not voice_input:
            logger.warning("No text transcribed")
            ui.show_warning(tr("notify.transcribe_fail"))
            return True

        if had_live_emissions and live_injector is not None:
            voice_input = strip_repeated_live_prefix(
                live_injector.emitted_text, voice_input,
            )
            if proofread_text:
                proofread_text = strip_repeated_live_prefix(
                    live_injector.emitted_text, proofread_text,
                )
            if not (voice_input or "").strip():
                return False

        return finalize_voice_pipeline(
            voice_input, proofread_text, history_manager, ui,
            saved_selected=saved_selected, saved_had_selected=saved_had_selected,
            latency=latency,
            force_paste=force_paste,
        )
    finally:
        latency.log_summary()
