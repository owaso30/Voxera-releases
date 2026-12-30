"""転写を指定言語・レジスタで整形（LLM）。"""
from __future__ import annotations

import logging
import re
from core.settings import settings_manager

logger = logging.getLogger(__name__)

_GROQ_TIMEOUT = 45.0
_groq_fallback_client = None
_groq_fallback_key: tuple[str, str] | None = None

# 設定キー multilingual_register と対応（UI は neutral / casual / academic / bullets の 4 種）
REGISTER_INSTRUCTIONS: dict[str, str] = {
    "neutral": (
        "Clear professional {target} for work. Keep meaning; add only what the input supports."
    ),
    "casual": "Friendly natural {target} for casual work chat.",
    "academic": "Precise {target} academic / peer-review tone for technical feedback.",
    "bullets": (
        "Format as a {target} bullet list (- or •), one line per item; empty items forbidden. "
        "Every bullet line MUST be written entirely in {target}, never in the spoken/source language."
    ),
}

# 旧スタイル ID → 現行 ID（settings.json の後方互換）
REGISTER_ALIASES: dict[str, str] = {
    "formal_email": "neutral",
    "brief_slack": "casual",
}

# multilingual_target_language 用（Whisper / UI と揃える）
TARGET_LANGUAGE_NAMES: dict[str, str] = {
    "en": "English",
    "ja": "Japanese",
    "zh": "Chinese",
    "ko": "Korean",
    "de": "German",
    "fr": "French",
    "es": "Spanish",
    "pt": "Portuguese",
    "ru": "Russian",
}

_SYSTEM_PREFIX_TRANSCRIPT = (
    "Convert speech transcript to polished written text. "
    "The entire output MUST be written entirely in {target} — never keep the spoken/source language. "
    "Output body only, no preface. Trim fillers if natural. "
    "No lines absent from input; no new facts, names, or numbers."
)

_SYSTEM_PREFIX_REWRITE = (
    "Rewrite the given text for the target language and style. "
    "The entire output MUST be written entirely in {target} — never keep any other language from the input. "
    "Output body only, no preface. Preserve meaning; no new facts, names, or numbers."
)

_LABEL_PATTERN = re.compile(
    r"^(?:Output|Result|Text|Translation|Rewritten text):\s*",
    re.IGNORECASE | re.MULTILINE,
)


def _strip_labels(text: str) -> str:
    if not text:
        return text
    return _LABEL_PATTERN.sub("", text).strip()


def build_user_message(transcript: str) -> str:
    return transcript.strip()


def normalize_register(register_id: str) -> str:
    rid = (register_id or "neutral").strip()
    rid = REGISTER_ALIASES.get(rid, rid)
    if rid not in REGISTER_INSTRUCTIONS:
        return "neutral"
    return rid


def build_system_prompt(
    target_lang_code: str,
    register_id: str,
    *,
    rewrite: bool = False,
) -> str:
    target = TARGET_LANGUAGE_NAMES.get(target_lang_code, "English")
    reg = REGISTER_INSTRUCTIONS.get(normalize_register(register_id), REGISTER_INSTRUCTIONS["neutral"])
    instruction = reg.format(target=target)
    prefix = _SYSTEM_PREFIX_REWRITE if rewrite else _SYSTEM_PREFIX_TRANSCRIPT
    return f"{prefix.format(target=target)}\n\n{instruction}"


def _call_openai_compatible(
    client,
    model: str,
    system: str,
    user: str,
    *,
    max_tokens: int,
) -> str:
    from core.retry import call_with_retry

    response = call_with_retry(
        client.chat.completions.create,
        max_retries=2,
        base_delay=0.5,
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=0.25,
        max_tokens=max_tokens,
    )
    return (response.choices[0].message.content or "").strip()


def _get_groq_fallback_client(api_key: str, base_url: str):
    """Groq フォールバック用クライアントをキーが変わるまで再利用する。"""
    global _groq_fallback_client, _groq_fallback_key
    cache_key = (api_key, base_url)
    if _groq_fallback_client is not None and _groq_fallback_key == cache_key:
        return _groq_fallback_client
    from groq import Groq

    kwargs: dict = {"api_key": api_key, "timeout": _GROQ_TIMEOUT}
    if base_url:
        kwargs["base_url"] = base_url
    _groq_fallback_client = Groq(**kwargs)
    _groq_fallback_key = cache_key
    return _groq_fallback_client


def compose_output(transcript: str, *, rewrite: bool = False) -> tuple[str, bool]:
    """転写を出力言語・体裁に合わせて書き起こす。成功時 (text, True)、失敗時 (原文に近い整形, False)。"""
    raw = (transcript or "").strip()
    if not raw:
        return "", True
    if len(raw) < 2:
        return raw, True

    target = settings_manager.get("multilingual_target_language", "en") or "en"
    register = normalize_register(
        settings_manager.get("multilingual_register", "neutral") or "neutral",
    )

    system = build_system_prompt(target, register, rewrite=rewrite)
    user = build_user_message(raw)
    max_tokens = min(max(len(raw) * 3, 128), 4096)

    import core.llm_client as llm_module

    if llm_module.llm_client.is_available() and llm_module.llm_client._client:
        try:
            text = _call_openai_compatible(
                llm_module.llm_client._client,
                llm_module.llm_client.model,
                system,
                user,
                max_tokens=max_tokens,
            )
            text = _strip_labels(text)
            if text:
                logger.info("Multilingual hub (LLM)")
                return text, True
        except Exception as e:
            logger.warning("Multilingual hub LLM failed: %s", e)

    from core.api_config import PROXY_LLM_MODEL, get_groq_config

    api_key, base_url = get_groq_config()
    if api_key:
        try:
            groq = _get_groq_fallback_client(api_key, base_url or "")
            text = _call_openai_compatible(
                groq,
                PROXY_LLM_MODEL,
                system,
                user,
                max_tokens=max_tokens,
            )
            text = _strip_labels(text)
            if text:
                logger.info("Multilingual hub (Groq fallback)")
                return text, True
        except Exception as e:
            logger.warning("Multilingual hub Groq failed: %s", e)

    logger.error("Multilingual hub: no LLM available or all calls failed")
    return raw, False
