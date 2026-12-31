"""
音声転写モジュール

Groq Whisper Large v3 Turbo を使用して音声をテキストに変換する。
辞書の認識優先単語と画面コンテキストを prompt に埋め込み、
固有名詞や専門用語の認識精度を向上させる。

パイプラインエンドポイント経由なら転写＋校正を 1 リクエストで完結できる。
"""
from __future__ import annotations

import io
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import httpx
from groq import Groq
from scipy.io import wavfile

from core.transcript_lang_match import whisper_language_bias_line
from core.unicode_sanitize import strip_utf16_surrogates

logger = logging.getLogger(__name__)

GROQ_TIMEOUT = 45.0
PIPELINE_TIMEOUT = 90.0

_pipeline_httpx_client = None
_pipeline_httpx_lock = threading.Lock()


def _get_pipeline_httpx_client():
    """プロキシへのパイプライン POST 用に接続を再利用（TLS / keep-alive）。"""
    global _pipeline_httpx_client

    with _pipeline_httpx_lock:
        if _pipeline_httpx_client is None:
            _pipeline_httpx_client = httpx.Client(
                timeout=PIPELINE_TIMEOUT,
                limits=httpx.Limits(max_keepalive_connections=4, max_connections=8),
                http2=False,
            )
        return _pipeline_httpx_client

# 音量が小さすぎる音声を正規化する際の目標ピーク値
_NORMALIZE_PEAK = 0.3
_MAX_FULL_PROMPT_CHARS = 420


@dataclass
class LiveTranscript:
    """ライブ転写の結果。segments が空なら時刻境界は使えない。"""

    text: str = ""
    segments: list[dict[str, Any]] = field(default_factory=list)
    response_format: str = "json"
    prompt_kind: str = "full"


def _segment_field(seg: Any, key: str, default: Any = None) -> Any:
    if isinstance(seg, dict):
        return seg.get(key, default)
    return getattr(seg, key, default)


def parse_whisper_segments(transcription: Any) -> list[dict[str, Any]]:
    """verbose_json の segments を {start,end,text} に正規化する。取れなければ空。"""
    raw = None
    if transcription is None:
        return []
    if isinstance(transcription, dict):
        raw = transcription.get("segments")
    else:
        raw = getattr(transcription, "segments", None)
        if raw is None:
            extra = getattr(transcription, "model_extra", None) or getattr(
                transcription, "__pydantic_extra__", None
            )
            if isinstance(extra, dict):
                raw = extra.get("segments")
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[dict[str, Any]] = []
    for item in raw:
        try:
            start = float(_segment_field(item, "start"))
            end = float(_segment_field(item, "end"))
        except (TypeError, ValueError):
            continue
        if end < start:
            continue
        text = str(_segment_field(item, "text", "") or "")
        out.append({"start": start, "end": end, "text": text})
    return out


def transcription_text_of(transcription: Any) -> str:
    if transcription is None:
        return ""
    if isinstance(transcription, str):
        return transcription.strip()
    if isinstance(transcription, dict):
        return str(transcription.get("text") or "").strip()
    if hasattr(transcription, "text"):
        return str(transcription.text or "").strip()
    return str(transcription).strip()


def _finalize_whisper_prompt(prompt: str) -> str:
    """制御文字を除き、Whisper / Worker 向けに prompt を短く保つ。"""
    p = strip_utf16_surrogates(prompt or "")
    p = "".join(ch for ch in p if ch in "\n\t" or (ord(ch) >= 32 and ord(ch) != 127))
    p = p.strip()
    if len(p) > _MAX_FULL_PROMPT_CHARS:
        p = p[:_MAX_FULL_PROMPT_CHARS].rstrip()
    return p


class Transcriber:
    """Groq Whisper Large v3 Turbo を使用した音声転写クラス。"""

    def __init__(
        self,
        api_key: str | None = None,
        language: str | None = None,
        sample_rate: int = 16000,
        base_url: str | None = None,
    ):
        self.api_key = api_key
        self.language = language
        self.sample_rate = sample_rate
        self.base_url = base_url
        self.client: Groq | None = None
        self._use_flac = self._check_flac_support()

        if self.api_key:
            try:
                kwargs: dict = {'api_key': self.api_key, 'timeout': GROQ_TIMEOUT}
                if self.base_url:
                    kwargs['base_url'] = self.base_url
                self.client = Groq(**kwargs)
                logger.info(
                    "Groq Whisper client initialized (lang=%s, endpoint=%s)",
                    language or 'en', self.base_url or 'https://api.groq.com',
                )
            except Exception as e:
                logger.warning("Failed to initialize Groq client: %s", e)
        else:
            logger.warning("Groq API key not provided.")

    # ---------------------------------------------------------------------------
    # 言語設定
    # ---------------------------------------------------------------------------

    def set_language(self, language: str | None) -> None:
        self.language = language

    # ---------------------------------------------------------------------------
    # 音声エンコード (FLAC 優先、WAV フォールバック)
    # ---------------------------------------------------------------------------

    @staticmethod
    def _check_flac_support() -> bool:
        try:
            import soundfile  # noqa: F401
            return True
        except ImportError:
            return False

    def _encode_audio(self, audio_data: np.ndarray) -> bytes:
        """音声を FLAC (利用可能な場合) または WAV にインメモリ変換する。"""
        audio_int16 = (audio_data * 32767).astype(np.int16)
        if self._use_flac:
            try:
                import soundfile as sf
                buf = io.BytesIO()
                sf.write(buf, audio_int16, self.sample_rate, format='FLAC')
                buf.seek(0)
                logger.debug("Audio encoded as FLAC (%d bytes)", buf.getbuffer().nbytes)
                return buf.read()
            except Exception as e:
                logger.debug("FLAC encoding failed, falling back to WAV: %s", e)

        buf = io.BytesIO()
        wavfile.write(buf, self.sample_rate, audio_int16)
        buf.seek(0)
        return buf.read()

    def _audio_file_info(self) -> tuple[str, str]:
        """(ファイル名, Content-Type) を返す。"""
        if self._use_flac:
            return 'audio.flac', 'audio/flac'
        return 'audio.wav', 'audio/wav'

    # ---------------------------------------------------------------------------
    # 前処理ユーティリティ
    # ---------------------------------------------------------------------------

    @staticmethod
    def _normalize_volume(audio_data: np.ndarray) -> np.ndarray:
        """ピーク値が小さすぎる音声にブーストをかける。"""
        peak = float(np.max(np.abs(audio_data)))
        if 0 < peak < _NORMALIZE_PEAK:
            audio_data = audio_data * (_NORMALIZE_PEAK / peak)
        return audio_data

    def _build_prompt(self, screen_context_words: list[str] | None = None) -> str:
        """辞書の認識優先単語と画面コンテキストから Whisper 用 prompt を生成する。"""
        from core.dictionary import dictionary_manager

        return dictionary_manager.get_recognition_prompt(
            screen_words=screen_context_words,
            whisper_language=self.language,
        )

    def _full_whisper_prompt(self, screen_context_words: list[str] | None) -> str:
        """辞書文＋言語固定の短いバイアスを結合（トークン制限内で短く保つ）。"""
        base = strip_utf16_surrogates(self._build_prompt(screen_context_words))
        bias = whisper_language_bias_line(self.language)
        if not bias:
            prompt = base
        elif not base:
            prompt = bias
        else:
            prompt = f"{bias}\n{base}"
        return _finalize_whisper_prompt(prompt)

    # ---------------------------------------------------------------------------
    # 転写 API
    # ---------------------------------------------------------------------------

    def transcribe(
        self,
        audio_data: np.ndarray,
        screen_context_words: list[str] | None = None,
        *,
        bias_only_prompt: bool = False,
        empty_prompt: bool = False,
    ) -> str:
        """Groq Whisper で音声→テキスト転写する（単独リクエスト）。

        bias_only_prompt=True のときは辞書・画面語を付けず、言語バイアス行のみを prompt にする
        （長い用語列が幻覚説明文を誘発する場合の再試行用）。
        empty_prompt=True のときは prompt なし（幻覚が続く場合の最終再試行）。
        """
        if self.client is None:
            logger.warning("Groq client not initialized. Cannot transcribe.")
            return ""
        if len(audio_data) == 0:
            logger.warning("Empty audio data, skipping transcription")
            return ""

        try:
            audio_data = self._normalize_volume(audio_data)
            if empty_prompt:
                prompt = ""
            elif bias_only_prompt:
                bias = whisper_language_bias_line(self.language)
                prompt = strip_utf16_surrogates(bias) if bias else ""
            else:
                prompt = self._full_whisper_prompt(screen_context_words)

            audio_bytes = self._encode_audio(audio_data)
            filename, content_type = self._audio_file_info()

            api_params: dict = {
                'file': (filename, audio_bytes, content_type),
                'model': 'whisper-large-v3-turbo',
                'language': self.language or 'en',
                # verbose_json より軽量（セグメントなし）。パイプライン経由と同等。
                'response_format': 'json',
            }
            if prompt:
                api_params['prompt'] = prompt

            from core.retry import call_with_retry
            transcription = call_with_retry(
                self.client.audio.transcriptions.create,
                max_retries=2,
                base_delay=0.35,
                **api_params,
            )

            return transcription_text_of(transcription)

        except Exception as e:
            logger.error("Transcription error: %s", e, exc_info=True)
            return ""

    def _live_prompt(
        self,
        screen_context_words: list[str] | None,
        *,
        bias_only_prompt: bool = False,
        empty_prompt: bool = False,
    ) -> tuple[str, str]:
        if empty_prompt:
            return "", "empty"
        if bias_only_prompt:
            bias = whisper_language_bias_line(self.language)
            return (strip_utf16_surrogates(bias) if bias else ""), "bias"
        return self._full_whisper_prompt(screen_context_words), "full"

    def _create_transcription(self, api_params: dict) -> Any:
        from core.retry import call_with_retry

        return call_with_retry(
            self.client.audio.transcriptions.create,
            max_retries=2,
            base_delay=0.35,
            **api_params,
        )

    def transcribe_live(
        self,
        audio_data: np.ndarray,
        screen_context_words: list[str] | None = None,
        *,
        bias_only_prompt: bool = False,
        empty_prompt: bool = False,
    ) -> LiveTranscript:
        """ライブ転写専用。verbose_json の segment 時刻を取り、非対応なら json に戻す。"""
        prompt, prompt_kind = self._live_prompt(
            screen_context_words,
            bias_only_prompt=bias_only_prompt,
            empty_prompt=empty_prompt,
        )
        empty = LiveTranscript(text="", segments=[], response_format="json", prompt_kind=prompt_kind)
        if self.client is None:
            logger.warning("Groq client not initialized. Cannot transcribe.")
            return empty
        if len(audio_data) == 0:
            logger.warning("Empty audio data, skipping transcription")
            return empty

        try:
            audio_data = self._normalize_volume(audio_data)
            audio_bytes = self._encode_audio(audio_data)
            filename, content_type = self._audio_file_info()
            base_params: dict = {
                "file": (filename, audio_bytes, content_type),
                "model": "whisper-large-v3-turbo",
                "language": self.language or "en",
            }
            if prompt:
                base_params["prompt"] = prompt

            verbose_attempts = (
                {
                    **base_params,
                    "response_format": "verbose_json",
                    "timestamp_granularities": ["segment"],
                },
                {**base_params, "response_format": "verbose_json"},
            )
            last_err: Exception | None = None
            for params in verbose_attempts:
                try:
                    transcription = self._create_transcription(params)
                    text = transcription_text_of(transcription)
                    segments = parse_whisper_segments(transcription)
                    return LiveTranscript(
                        text=text,
                        segments=segments,
                        response_format="verbose_json",
                        prompt_kind=prompt_kind,
                    )
                except Exception as e:
                    last_err = e
                    logger.info("Live verbose_json unavailable, trying fallback: %s", e)

            json_params = {**base_params, "response_format": "json"}
            transcription = self._create_transcription(json_params)
            if last_err is not None:
                logger.warning("Live transcription fell back to json without segments")
            return LiveTranscript(
                text=transcription_text_of(transcription),
                segments=[],
                response_format="json",
                prompt_kind=prompt_kind,
            )
        except Exception as e:
            logger.error("Live transcription error: %s", e, exc_info=True)
            return empty

    def transcribe_pipeline(
        self,
        audio_data: np.ndarray,
        screen_context_words: list[str] | None = None,
        *,
        skip_pipeline_proofread: bool = False,
    ) -> tuple[str, str | None]:
        """パイプライン: 転写＋（任意で）Worker 内校正を 1 リクエストで実行する。

        skip_pipeline_proofread=True のときは Groq 転写のみ（Worker の LLM 往復を省略）。
        失敗時は ('', None) を返し、呼び出し元で通常フローにフォールバックする。
        """
        if not self.api_key or not self.base_url or len(audio_data) == 0:
            return '', None

        from core.api_throttle import acquire_proxy_slot, effective_pipeline_proxy_rpm

        try:
            acquire_proxy_slot(effective_pipeline_proxy_rpm())

            audio_data = self._normalize_volume(audio_data)
            prompt = self._full_whisper_prompt(screen_context_words)

            audio_bytes = self._encode_audio(audio_data)
            filename, content_type = self._audio_file_info()

            files = {'file': (filename, audio_bytes, content_type)}
            data: dict[str, str] = {
                'model': 'whisper-large-v3-turbo',
                # verbose セグメントなしで Groq 応答を軽くし、パースも速くする
                'response_format': 'json',
                'language': self.language or 'en',
            }
            if prompt:
                data['prompt'] = prompt

            url = f'{self.base_url}/v1/pipeline/transcribe'
            headers = {'Authorization': f'Bearer {self.api_key}'}
            if skip_pipeline_proofread:
                headers['X-Voxera-Skip-Pipeline-Proofread'] = '1'
            client = _get_pipeline_httpx_client()
            max_attempts = 5
            base_delay = 1.0
            for attempt in range(max_attempts):
                resp = client.post(
                    url,
                    files=files,
                    data=data,
                    headers=headers,
                )
                if resp.status_code in (429, 503):
                    if attempt < max_attempts - 1:
                        delay = min(base_delay * (2**attempt), 30.0)
                        logger.warning(
                            'Pipeline HTTP %s — retry in %.1fs (%d/%d)',
                            resp.status_code, delay, attempt + 1, max_attempts,
                        )
                        time.sleep(delay)
                        continue
                try:
                    resp.raise_for_status()
                except httpx.HTTPStatusError:
                    break
                result = resp.json()
                raw_text = (result.get('text') or '').strip()
                proofread_text = result.get('proofread_text')
                if proofread_text:
                    proofread_text = proofread_text.strip()
                return raw_text, proofread_text
            return '', None

        except Exception as e:
            logger.debug("Pipeline transcribe unavailable, will fall back: %s", e)
            return '', None
