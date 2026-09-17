"""
Transcriber.transcribe_pipeline が多言語で正しい Whisper language を送ることのテスト。

groq / scipy / numpy が無い環境ではファイル全体をスキップする。
"""
from __future__ import annotations

import pytest

pytest.importorskip('numpy', reason='Transcriber が numpy を使用')
pytest.importorskip('scipy', reason='Transcriber が scipy.io.wavfile を使用')
pytest.importorskip('groq', reason='Transcriber が Groq クライアントを import')

import numpy as np

from core.transcriber import Transcriber


@pytest.fixture
def short_audio() -> np.ndarray:
    return np.zeros(8000, dtype=np.float32)


def test_transcribe_pipeline_includes_whisper_language(monkeypatch, short_audio):
    """パイプライン multipart の data に Whisper の language が載ること。"""
    captured: dict = {}

    class _Resp:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {'text': 'hello world', 'proofread_text': None}

    class _Client:
        def post(self, url, files=None, data=None, headers=None):
            captured['url'] = url
            captured['data'] = dict(data) if data else {}
            captured['headers'] = dict(headers or {})
            return _Resp()

    monkeypatch.setattr('core.transcriber._get_pipeline_httpx_client', lambda: _Client())
    monkeypatch.setattr('core.api_throttle.acquire_proxy_slot', lambda _rpm: None)

    tr = Transcriber(
        api_key='test-token',
        language='de',
        base_url='https://proxy.example',
    )
    raw, proof = tr.transcribe_pipeline(short_audio)
    assert raw == 'hello world'
    assert proof is None
    assert captured['data'].get('language') == 'de'
    assert captured['data'].get('model') == 'whisper-large-v3-turbo'
    assert captured['data'].get('response_format') == 'json'
    assert 'X-Voxera-Skip-Pipeline-Proofread' not in (captured.get('headers') or {})


def test_transcribe_pipeline_skip_proofread_header(monkeypatch, short_audio):
    captured: dict = {}

    class _Resp:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {'text': 'x', 'proofread_text': None}

    class _Client:
        def post(self, url, files=None, data=None, headers=None):
            captured['headers'] = dict(headers or {})
            return _Resp()

    monkeypatch.setattr('core.transcriber._get_pipeline_httpx_client', lambda: _Client())
    monkeypatch.setattr('core.api_throttle.acquire_proxy_slot', lambda _rpm: None)

    tr = Transcriber(api_key='t', language='ja', base_url='https://proxy.example')
    tr.transcribe_pipeline(short_audio, skip_pipeline_proofread=True)
    assert captured['headers'].get('X-Voxera-Skip-Pipeline-Proofread') == '1'


@pytest.mark.parametrize(
    'whisper_lang',
    ['en', 'zh', 'ko', 'fr', 'es', 'pt', 'ru'],
)
def test_transcribe_pipeline_language_param_variants(monkeypatch, short_audio, whisper_lang: str):
    """主要言語コードがそのままフォームに載ること。"""
    captured: dict = {}

    class _Resp:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {'text': 'x', 'proofread_text': None}

    class _Client:
        def post(self, url, files=None, data=None, headers=None):
            captured['data'] = dict(data) if data else {}
            return _Resp()

    monkeypatch.setattr('core.transcriber._get_pipeline_httpx_client', lambda: _Client())
    monkeypatch.setattr('core.api_throttle.acquire_proxy_slot', lambda _rpm: None)

    tr = Transcriber(
        api_key='t',
        language=whisper_lang,
        base_url='https://proxy.example',
    )
    tr.transcribe_pipeline(short_audio)
    assert captured['data'].get('language') == whisper_lang


def test_transcribe_pipeline_none_language_defaults_to_en(monkeypatch, short_audio):
    """language=None のときは form に language=en を付けること。"""
    captured: dict = {}

    class _Resp:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {'text': 'ok', 'proofread_text': None}

    class _Client:
        def post(self, url, files=None, data=None, headers=None):
            captured['data'] = dict(data) if data else {}
            return _Resp()

    monkeypatch.setattr('core.transcriber._get_pipeline_httpx_client', lambda: _Client())
    monkeypatch.setattr('core.api_throttle.acquire_proxy_slot', lambda _rpm: None)

    tr = Transcriber(
        api_key='test-token',
        language=None,
        base_url='https://proxy.example',
    )
    tr.transcribe_pipeline(short_audio)
    assert captured['data'].get('language') == 'en'
