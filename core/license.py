"""
プラン管理モジュール

アカウントの plan_type に基づき Free / Pro の機能と月次ワード使用量を管理する。
使用量はクラウド（/sync/usage）と同期し、ローカル JSON は使わない。

注意:
このファイル名・クラス名は歴史的経緯で `license` になっているが、
現状は「ライセンスキー検証」ではなく「プラン/使用量管理」を担う。
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import date
from typing import Any

from core.billing_period import current_quota_period, period_id_string

logger = logging.getLogger(__name__)

PLAN_FREE = 'free'
PLAN_PRO = 'pro'

PLAN_FEATURES = {
    PLAN_FREE: {
        'max_words_per_month': 1500,
        'max_dictionary_words': 800,
        'proofreading': True,
        'custom_instructions': True,
        'selection_edit': True,
        'screen_context': True,
        'special_commands': True,
    },
    PLAN_PRO: {
        'max_words_per_month': -1,
        'max_dictionary_words': 800,
        'proofreading': True,
        'custom_instructions': True,
        'selection_edit': True,
        'screen_context': True,
        'special_commands': True,
    },
}


class LicenseManager:
    """
    プラン管理クラス

    - アカウントの plan_type に基づく機能制御
    - ワード数カウント（Free: 起算日ベースの期間）
    """

    def __init__(self):
        self._data: dict[str, Any] = {}
        self._plan = PLAN_FREE
        self._valid = False
        self._words_used = 0
        self._chars_month = ''
        self._usage_push_lock = threading.Lock()
        self._usage_push_pending = False
        self._usage_push_running = False
        self._refresh_plan_from_account()
        self.sync_quota_from_account()
        self._reset_usage_period_if_needed()

    def sync_quota_from_account(self) -> None:
        """セッションで取得した起算日（月中の日）を反映する。"""
        try:
            from core.account import account_manager
        except Exception:
            return
        if not account_manager.is_logged_in:
            return
        dom = getattr(account_manager, 'usage_quota_day_of_month', None)
        if dom is not None:
            try:
                d = int(dom)
                if 1 <= d <= 31:
                    self._data['quota_day_of_month'] = d
            except (TypeError, ValueError):
                pass

    def clear_for_logout(self) -> None:
        """サインアウト時: 他ユーザーの使用量・クォータをメモリに残すと不整合の原因になる。"""
        self._words_used = 0
        self._chars_month = ""
        self._data.clear()
        self._refresh_plan_from_account()
        self.sync_quota_from_account()
        self._reset_usage_period_if_needed()

    def apply_usage_from_cloud(self, blob: dict[str, Any] | None) -> None:
        """クラウドプル結果をメモリに反映する。"""
        if not blob:
            return
        w = blob.get('words_used_this_month')
        if w is not None:
            self._words_used = int(w or 0)
        else:
            # 旧クライアントの文字ベース値は引き継がない（新仕様はワード）
            self._words_used = 0
        self._chars_month = blob.get('chars_month') or ''
        for k in ('chars_quota_period_start', 'quota_day_of_month', 'cached_plan'):
            if k in blob and blob[k] is not None:
                self._data[k] = blob[k]

    def _reset_usage_period_if_needed(self) -> None:
        today = date.today()

        dom = self._data.get('quota_day_of_month')
        if dom is None:
            self.sync_quota_from_account()
            dom = self._data.get('quota_day_of_month')

        if dom is not None:
            try:
                d = int(dom)
                if not (1 <= d <= 31):
                    raise ValueError
            except (TypeError, ValueError):
                dom = None

        if dom is not None:
            ps, _ = current_quota_period(int(dom), today)
            pid = period_id_string(ps)
            if self._data.get('chars_quota_period_start') != pid:
                self._words_used = 0
                self._data['chars_quota_period_start'] = pid
                self._chars_month = ''
            self._save()
            return

        current_month = time.strftime('%Y-%m')
        if self._chars_month != current_month:
            self._words_used = 0
            self._chars_month = current_month
            self._save()

    def _usage_payload(self) -> dict[str, Any]:
        self._data.update({
            'cached_plan': self._plan,
            'words_used_this_month': self._words_used,
            'chars_month': self._chars_month,
            'chars_quota_period_start': self._data.get('chars_quota_period_start'),
            'quota_day_of_month': self._data.get('quota_day_of_month'),
        })
        return dict(self._data)

    def _save(self) -> None:
        self._data.update({
            'cached_plan': self._plan,
            'words_used_this_month': self._words_used,
            'chars_month': self._chars_month,
            'chars_quota_period_start': self._data.get('chars_quota_period_start'),
            'quota_day_of_month': self._data.get('quota_day_of_month'),
        })
        self._enqueue_usage_push()

    def _enqueue_usage_push(self) -> None:
        """クラウド利用量 PUT は注入を待たせない。失敗はログのみ。"""
        try:
            from core.account import account_manager

            if not account_manager.is_logged_in:
                return
        except Exception as e:  # noqa: BLE001
            logger.debug('Usage cloud sync error: %s', e)
            return

        start_worker = False
        with self._usage_push_lock:
            self._usage_push_pending = True
            if not self._usage_push_running:
                self._usage_push_running = True
                start_worker = True
        if start_worker:
            threading.Thread(
                target=self._usage_push_loop,
                daemon=True,
                name='vox-usage-push',
            ).start()

    def _usage_push_loop(self) -> None:
        while True:
            with self._usage_push_lock:
                if not self._usage_push_pending:
                    self._usage_push_running = False
                    return
                self._usage_push_pending = False
            try:
                from core.account import account_manager
                from core.sync import sync_manager

                if account_manager.is_logged_in:
                    ok, msg = sync_manager.push_usage(self._usage_payload())
                    if not ok:
                        logger.debug('Failed to push usage to cloud: %s', msg)
            except Exception as e:  # noqa: BLE001
                logger.debug('Usage cloud sync error: %s', e)

    def get_usage_snapshot(self) -> dict[str, Any]:
        """設定画面表示・IPC 用。"""
        self._refresh_plan_from_account()
        self.sync_quota_from_account()
        self._reset_usage_period_if_needed()
        limit = self.words_limit
        today = date.today()
        dom = self._data.get('quota_day_of_month')
        period_start: str | None = None
        period_end: str | None = None
        if dom is not None:
            try:
                ps, pe = current_quota_period(int(dom), today)
                period_start = ps.isoformat()
                period_end = pe.isoformat()
            except (TypeError, ValueError):
                pass
        return {
            'plan': self._plan,
            'words_used': self._words_used,
            'words_limit': limit,
            'unlimited': limit == -1,
            'period_start': period_start,
            'period_end': period_end,
            'quota_day_of_month': dom,
            'legacy_calendar_month': bool(not dom and self._chars_month),
        }

    @property
    def plan(self) -> str:
        self._refresh_plan_from_account()
        return self._plan

    @property
    def is_active(self) -> bool:
        return self._valid

    @property
    def is_free(self) -> bool:
        return self._plan == PLAN_FREE

    @property
    def plan_display_name(self) -> str:
        names = {
            PLAN_FREE: 'Free',
            PLAN_PRO: 'Pro',
        }
        return names.get(self._plan, self._plan)

    @property
    def words_used(self) -> int:
        return self._words_used

    @property
    def words_limit(self) -> int:
        return self.get_feature('max_words_per_month')

    def get_feature(self, feature_key: str):
        self._refresh_plan_from_account()
        features = PLAN_FEATURES.get(self._plan, PLAN_FEATURES[PLAN_FREE])
        return features.get(feature_key)

    def can_use_words(self, word_count: int = 0) -> bool:
        limit = self.words_limit
        if limit == -1:
            return True
        return (self._words_used + word_count) <= limit

    def record_usage_words(self, word_count: int) -> None:
        self._reset_usage_period_if_needed()
        self._words_used += word_count
        self._save()

    def _refresh_plan_from_account(self) -> None:
        try:
            from core.account import account_manager
        except Exception:
            self._plan = PLAN_FREE
            self._valid = False
            return

        plan_type = getattr(account_manager, 'plan_type', PLAN_FREE) or PLAN_FREE
        if plan_type not in PLAN_FEATURES:
            plan_type = PLAN_FREE
        self._plan = plan_type
        self._valid = self._plan == PLAN_PRO


license_manager = LicenseManager()
