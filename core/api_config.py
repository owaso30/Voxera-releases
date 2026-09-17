"""
API 接続設定モジュール

全リクエストは **Voxera プロキシ**（Cloudflare Worker）経由。

認証:
    - ログイン済み: ``account_manager.session_token`` を Bearer に使う
    - 未ログイン（Free）: 下記 ``APP_TOKEN``

URL の扱い（SDK の挙動に合わせる）:
    - **LLM（OpenAI 互換）**: ``base_url`` は ``…/openai/v1`` まで含める（SDK がパスを連結）
    - **Groq 転写**: ``base_url`` はプロキシのドメインルートのみ（SDK が ``/openai/v1/audio/...`` を付与）
"""
from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 既定値（本番プロキシ・モデル・課金リンク）
# ---------------------------------------------------------------------------

PROXY_BASE_URL = 'https://voxera-api.owaso.workers.dev'
PROXY_LLM_MODEL = 'gpt-4o-mini'


def iter_proxy_base_urls() -> list[str]:
    """
    OAuth / セッション検証などで順に試すプロキシのベース URL。

    VOXERA_PROXY_URL: 単一オーバーライド時はそれのみ。
    それ以外は PROXY_BASE_URL に続けて VOXERA_PROXY_URL_ALT（任意）を並べる。
    China ネットワークなどで *.workers.dev だけブロックされる場合、同一 Worker の
    カスタムドメインを VOXERA_PROXY_URL_ALT で渡すとフォールバックできる。
    """
    out: list[str] = []

    # 互換: 単一 URL 指定（最優先）
    env_single = (os.getenv('VOXERA_PROXY_URL') or '').strip()
    if env_single:
        for raw in env_single.split(","):
            u = raw.strip().rstrip('/')
            if u and u not in out:
                out.append(u)

    # 新規: 複数 URL 指定（カンマ/セミコロン区切り）
    env_multi = (os.getenv('VOXERA_PROXY_URLS') or '').strip()
    if env_multi:
        chunks = env_multi.replace(";", ",").split(",")
        for raw in chunks:
            u = raw.strip().rstrip('/')
            if u and u not in out:
                out.append(u)

    if not out:
        out.append(PROXY_BASE_URL.rstrip('/'))

    alt = (os.getenv('VOXERA_PROXY_URL_ALT') or '').strip().rstrip('/')
    if alt and alt not in out:
        out.append(alt)
    return out

# Polar Checkout Link — Products → Checkout Links で発行。空なら UI からアップグレードを開かない。
POLAR_CHECKOUT_URL = 'https://buy.polar.sh/polar_cl_sCfpbxHSB58XJGmWmtyrXP5T8CbmrSWwV0SEk2fQzGC'


# Free プラン用アプリトークン（本番値は公開スナップショットに載せていません）
APP_TOKEN = 'YOUR_APP_TOKEN'


def _get_proxy_url() -> str:
    """プロキシ URL を返す（環境変数でオーバーライド可能）。"""
    urls = iter_proxy_base_urls()
    return urls[0] if urls else PROXY_BASE_URL


def _get_auth_token() -> str:
    """認証トークンを返す（現状はアプリトークンのみ）。"""
    return APP_TOKEN


def get_groq_config() -> tuple[str, str]:
    """Groq API (音声転写) の接続情報を返す。

    Returns:
        (api_key, base_url)
    """
    # ログイン必須システム: API 呼び出しは session_token を優先
    from core.account import account_manager
    token = account_manager.session_token.strip() if account_manager.session_token else ''
    return (token if token else _get_auth_token()), _get_proxy_url()


def get_llm_config() -> tuple[str, str, str]:
    """LLM API (校正・カスタム指示) の接続情報を返す。

    Returns:
        (api_key, model, base_url)
    """
    proxy = _get_proxy_url()
    from core.account import account_manager
    token = account_manager.session_token.strip() if account_manager.session_token else ''
    return (token if token else _get_auth_token()), PROXY_LLM_MODEL, f'{proxy}/openai/v1'
