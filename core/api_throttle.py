"""
プロキシ（パイプライン）呼び出しのクライアント側スロットリング（任意）。

既定 0（無効）: 体感遅延を避け、レートは Worker 側に任せる。
>0 のときのみ RPM に応じた最小間隔を空ける（サーバー上限でクリップ）。
"""
from __future__ import annotations

import threading
import time

# server/src/constants.js と同値に保つ（Free / Pro の分間上限）
_PIPELINE_RPM_CAP_FREE = 15
_PIPELINE_RPM_CAP_PRO = 60

_lock = threading.Lock()
_last_proxy_monotonic = 0.0


def effective_pipeline_proxy_rpm() -> int:
    """
    settings の proxy_client_rpm（0=スロットリング無効）を、ログイン状態とプランに応じた
    サーバー上限以下に抑えた実効 RPM を返す。
    """
    from core.account import account_manager
    from core.settings import settings_manager

    raw = settings_manager.get('proxy_client_rpm', 0)
    try:
        configured = int(raw)
    except (TypeError, ValueError):
        configured = 0
    if configured <= 0:
        return 0
    pt = (account_manager.plan_type or 'free').strip().lower()
    is_pro = account_manager.is_logged_in and pt == 'pro'
    tier_cap = _PIPELINE_RPM_CAP_PRO if is_pro else _PIPELINE_RPM_CAP_FREE
    return min(configured, tier_cap)


def acquire_proxy_slot(rpm: int) -> None:
    """次のプロキシ POST まで待機する。rpm<=0 は無制限。"""
    if rpm <= 0:
        return
    interval = 60.0 / float(max(1, rpm))
    global _last_proxy_monotonic
    with _lock:
        now = time.monotonic()
        wait = _last_proxy_monotonic + interval - now
        if wait > 0:
            time.sleep(wait)
        _last_proxy_monotonic = time.monotonic()
