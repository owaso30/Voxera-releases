"""
アカウント管理モジュール

OAuth（Google / Microsoft）で取得したセッショントークンをメモリに保持し、
バックエンドと連携してプラン情報などを取得する。

セッションの継続のため、**session_token のみ** `session.json` に保存する（設定・辞書・履歴などのユーザーデータはクラウドのみ）。

想定フロー:
  - アプリの「Sign in with …」から OAuth (PKCE) を行い、session_token を取得
  - /auth/session で plan_type などを再取得して表示
"""

import json
import logging
import os
from dataclasses import dataclass
from typing import Any, Optional, Tuple

import urllib.request
import urllib.error

from .api_config import _get_proxy_url, iter_proxy_base_urls  # type: ignore[attr-defined]
from .app_paths import get_data_dir

logger = logging.getLogger(__name__)


def _get_account_file_path() -> str:
    """後方互換: 旧 account.json からトークンを読み取る場合のみ使用。"""
    return os.path.join(get_data_dir(), "account.json")


ACCOUNT_FILE = _get_account_file_path()


def _get_session_file_path() -> str:
    """永続化するのは session_token のみ。"""
    return os.path.join(get_data_dir(), "session.json")


SESSION_FILE = _get_session_file_path()


def _sanitize_customer_portal_url(url: str) -> str:
    """移行前の決済ポータル URL が account.json に残っていた場合は破棄する。"""
    u = (url or "").strip()
    if not u:
        return ""
    # 以前のプロバイダのホスト（利用終了）
    if "lemonsqueezy.com" in u.lower():
        return ""
    return u


def _is_non_polar_cached_billing(raw_portal_url: str, last_billing_event: str) -> bool:
    """
    Polar の Webhook はイベント種別が subscription.updated のようにドット区切り。
    旧プロキシは Lemon の subscription_*（アンダースコア）を last_billing_event に保存していた。
    いずれかに該当するキャッシュは表示・保存しない（Polar 再同期まで free 扱い）。

    Polar Webhook 済み（last_billing_event が subscription.*）なら、
    customer_portal_url に旧 Lemon URL が残っていても Pro を維持する。
    """
    ev = (last_billing_event or "").strip()
    if ev.startswith("subscription."):
        return False
    rp = (raw_portal_url or "").strip()
    if rp and "lemonsqueezy.com" in rp.lower():
        return True
    if ev.startswith("subscription_"):
        return True
    return False


def _polar_only_account_fields_from_server(
    user: dict,
) -> Tuple[str, str, str, str, str, str, str]:
    """
    /auth/session の user オブジェクトから Polar 移行後に有効なフィールドだけ返す。

    Returns:
        plan_type, subscription_status, subscription_variant_id,
        subscription_renews_at, subscription_ends_at, customer_portal_url, last_billing_event
    """
    raw_portal = (user.get("customer_portal_url") or "").strip()
    last_ev = (user.get("last_billing_event") or "").strip()
    if _is_non_polar_cached_billing(raw_portal, last_ev):
        return (
            "free",
            "",
            "",
            "",
            "",
            "",
            "",
        )
    return (
        user.get("plan_type") or "free",
        user.get("subscription_status") or "",
        user.get("subscription_variant_id") or "",
        user.get("subscription_renews_at") or "",
        user.get("subscription_ends_at") or "",
        _sanitize_customer_portal_url(raw_portal),
        last_ev,
    )


@dataclass
class AccountInfo:
    user_id: str
    email: str
    plan_type: str = "free"
    subscription_status: str = ""
    subscription_variant_id: str = ""
    subscription_renews_at: str = ""
    subscription_ends_at: str = ""
    customer_portal_url: str = ""
    last_billing_event: str = ""
    # /auth/session の api_usage_this_month（当月のプロキシ利用集計）
    api_usage_this_month: Optional[dict[str, Any]] = None
    # サーバー users.usage_quota_day_of_month（1–31）。Free 文字クォータの起算日。
    usage_quota_day_of_month: Optional[int] = None
    created_at: str = ""


class AccountManager:
    def __init__(self):
        self._session_token: str = ""
        self._account: Optional[AccountInfo] = None
        self._load()

    # ------------------------------------------------------------------
    # 永続化
    # ------------------------------------------------------------------

    def reload_from_disk(self) -> None:
        """session.json を再読込してセッションを復元する。"""
        self._session_token = ""
        self._account = None
        self._load()

    def _read_session_token_from_disk(self) -> str:
        """session.json を優先し、なければ旧 account.json の session_token を読む。"""
        for path in (SESSION_FILE, ACCOUNT_FILE):
            if not os.path.exists(path):
                continue
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                tok = (data.get("session_token") or "").strip()
                if tok:
                    return tok
            except (json.JSONDecodeError, OSError, TypeError) as e:
                logger.warning("Failed to read session file %s: %s", path, e)
        return ""

    def _clear_session_files(self) -> None:
        for path in (SESSION_FILE, ACCOUNT_FILE):
            try:
                if os.path.exists(path):
                    os.remove(path)
            except OSError as e:
                logger.warning("Failed to remove %s: %s", path, e)

    def _persist_session_token(self) -> None:
        """ログイン中のみ session.json にトークンを書く。ログアウト時はファイル削除。"""
        tok = (self._session_token or "").strip()
        try:
            if not tok:
                self._clear_session_files()
                return
            os.makedirs(os.path.dirname(SESSION_FILE), exist_ok=True)
            with open(SESSION_FILE, "w", encoding="utf-8") as f:
                json.dump({"session_token": tok}, f, indent=2, ensure_ascii=False)
            if os.path.exists(ACCOUNT_FILE):
                try:
                    os.remove(ACCOUNT_FILE)
                except OSError:
                    pass
        except OSError as e:
            logger.warning("Failed to persist session: %s", e)

    def _load(self) -> None:
        """起動時: 保存済みトークンを /auth/session で検証して復元する。"""
        token = self._read_session_token_from_disk()
        if not token:
            return
        ok, account_or_err = self._fetch_session_info(token)
        if not ok:
            logger.info("Stored session is invalid (%s); clearing.", account_or_err)
            self._clear_session_files()
            return
        account: AccountInfo = account_or_err  # type: ignore[assignment]
        self._session_token = token
        self._account = account
        self._pull_usage_to_align_sync_version()
        self._sync_local_char_quota_cache()
        self._persist_session_token()
        logger.info(
            "Session restored from disk: user_id=%s, email=%s",
            account.user_id,
            account.email,
        )

    def to_ui_json(self) -> dict[str, Any]:
        """Web UI（data_read account）向け JSON。未ログイン時は空トークン。"""
        if not self.is_logged_in:
            return {"session_token": "", "user": None}
        user_obj: dict[str, Any] = {
            "id": self.user_id,
            "email": self.email,
            "plan_type": self.plan_type,
            "subscription_status": self.subscription_status,
            "subscription_variant_id": self.subscription_variant_id,
            "subscription_renews_at": self.subscription_renews_at,
            "subscription_ends_at": self.subscription_ends_at,
            "customer_portal_url": self.customer_portal_url,
            "last_billing_event": self.last_billing_event,
        }
        if self._account and self._account.api_usage_this_month is not None:
            user_obj["api_usage_this_month"] = self._account.api_usage_this_month
        if self._account and self._account.usage_quota_day_of_month is not None:
            user_obj["usage_quota_day_of_month"] = self._account.usage_quota_day_of_month
        if self._account and self._account.created_at:
            user_obj["created_at"] = self._account.created_at
        return {"session_token": self._session_token, "user": user_obj}

    # ------------------------------------------------------------------
    # プロパティ
    # ------------------------------------------------------------------

    @property
    def is_logged_in(self) -> bool:
        return bool(self._session_token and self._account)

    @property
    def session_token(self) -> str:
        return self._session_token

    @property
    def user_id(self) -> str:
        return self._account.user_id if self._account else ""

    @property
    def email(self) -> str:
        return self._account.email if self._account else ""

    @property
    def plan_type(self) -> str:
        return self._account.plan_type if self._account else "free"

    @property
    def subscription_status(self) -> str:
        return self._account.subscription_status if self._account else ""

    @property
    def subscription_variant_id(self) -> str:
        return self._account.subscription_variant_id if self._account else ""

    @property
    def subscription_renews_at(self) -> str:
        return self._account.subscription_renews_at if self._account else ""

    @property
    def subscription_ends_at(self) -> str:
        return self._account.subscription_ends_at if self._account else ""

    @property
    def customer_portal_url(self) -> str:
        return self._account.customer_portal_url if self._account else ""

    @property
    def last_billing_event(self) -> str:
        return self._account.last_billing_event if self._account else ""

    @property
    def api_usage_this_month(self) -> Optional[dict[str, Any]]:
        return self._account.api_usage_this_month if self._account else None

    @property
    def usage_quota_day_of_month(self) -> Optional[int]:
        return self._account.usage_quota_day_of_month if self._account else None

    @property
    def created_at(self) -> str:
        return self._account.created_at if self._account else ""

    # ------------------------------------------------------------------
    # パブリック API
    # ------------------------------------------------------------------

    def _sync_local_char_quota_cache(self) -> None:
        try:
            from core.license import license_manager

            license_manager.sync_quota_from_account()
            license_manager._reset_usage_period_if_needed()
        except Exception:
            pass

    def _pull_usage_to_align_sync_version(self) -> None:
        """
        セッションが有効な直後: /sync/usage GET でサーバー version（ETag 相当）を取り込む。

        ログアウトで sync._usage_version を 0 に戻したあと、set_session 内の
        _sync_local_char_quota_cache → _reset → _save → push_usage が
        先に走ると version 0 で PATCH し「Version conflict」になるため、
        その前に必ず呼ぶ。起動時の _load からの復帰も同じ。
        """
        try:
            from core.license import license_manager
            from core.sync import sync_manager

            ok_u, udata, _msg = sync_manager.pull_usage()
            if ok_u and udata is not None:
                license_manager.apply_usage_from_cloud(udata)
        except Exception:  # noqa: BLE001
            pass

    def logout(self) -> None:
        self._session_token = ""
        self._account = None
        self._clear_session_files()
        try:
            from core.sync import sync_manager

            sync_manager.reset_versions_on_logout()
        except Exception:  # noqa: BLE001
            pass
        try:
            from core.license import license_manager

            license_manager.clear_for_logout()
        except Exception:  # noqa: BLE001
            pass

    def set_session_token(self, token: str) -> Tuple[bool, str]:
        """
        既にバックエンドで発行済みのセッショントークンを設定し、
        /auth/session に問い合わせて有効性を検証する。
        """
        token = token.strip()
        if not token:
            return False, "session_token is empty"

        ok, account_or_err = self._fetch_session_info(token)
        if not ok:
            return False, account_or_err  # error message

        account: AccountInfo = account_or_err  # type: ignore[assignment]
        self._session_token = token
        self._account = account
        self._pull_usage_to_align_sync_version()
        self._sync_local_char_quota_cache()
        self._persist_session_token()
        logger.info("Account session updated: user_id=%s, email=%s, plan=%s", account.user_id, account.email, account.plan_type)
        return True, "ok"

    def refresh_session(self) -> Tuple[bool, str]:
        """
        現在のセッショントークンで /auth/session を叩き、plan_type 等を再取得する。
        """
        token = (self._session_token or "").strip()
        if not token:
            return False, "not_logged_in"

        ok, account_or_err = self._fetch_session_info(token)
        if not ok:
            return False, account_or_err  # error message

        account: AccountInfo = account_or_err  # type: ignore[assignment]
        self._account = account
        self._pull_usage_to_align_sync_version()
        self._sync_local_char_quota_cache()
        self._persist_session_token()
        logger.info(
            "Account session refreshed: user_id=%s, email=%s, plan=%s",
            account.user_id, account.email, account.plan_type,
        )
        return True, "ok"

    def fetch_polar_portal_session_url(self) -> Tuple[str, str]:
        """
        Polar の Customer Session API を Worker 経由で呼び、事前認証済みポータル URL を取得する。

        Returns:
            (customer_portal_url, fallback_url)
            成功時 (url, "")、失敗時は ("", fallback) または ("", "")。
        """
        token = (self._session_token or "").strip()
        if not token:
            return ("", "")

        base_url = _get_proxy_url().rstrip("/")
        url = f"{base_url}/billing/polar/portal-session"
        req = urllib.request.Request(
            url,
            method="GET",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "User-Agent": "Voxera/1.0 (+https://voxera)",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                body = resp.read().decode("utf-8")
                data = json.loads(body)
            pu = (data.get("customer_portal_url") or "").strip()
            return (pu, "") if pu else ("", "")
        except urllib.error.HTTPError as e:
            fb = ""
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", errors="replace")
                data = json.loads(err_body)
                fb = (data.get("fallback_url") or "").strip()
                detail = data.get("detail") or data.get("message") or data.get("error")
                if isinstance(detail, (dict, list)):
                    detail = json.dumps(detail, ensure_ascii=False)[:500]
                elif detail is not None:
                    detail = str(detail)[:500]
                else:
                    detail = ""
                if detail:
                    logger.warning(
                        "Polar portal session HTTP %s: %s",
                        e.code,
                        detail,
                    )
                else:
                    logger.warning(
                        "Polar portal session HTTP %s: %s",
                        e.code,
                        err_body[:400] if err_body else "(empty body)",
                    )
            except Exception:
                logger.warning("Polar portal session HTTP error: %s", e.code)
            return ("", fb)
        except Exception as e:
            logger.warning("Polar portal session request failed: %s", e)
            return ("", "")

    def fetch_polar_checkout_session_url(self) -> Tuple[str, str]:
        """
        Polar Checkout Session API を Worker 経由で呼び、事前認証済みチェックアウト URL を取得する。

        Returns:
            (checkout_url, error_message)
            成功時 (url, "")。失敗時 ("", message)。
        """
        token = (self._session_token or "").strip()
        if not token:
            return ("", "not_logged_in")

        base_url = _get_proxy_url().rstrip("/")
        url = f"{base_url}/billing/polar/checkout-session"
        req = urllib.request.Request(
            url,
            method="GET",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "User-Agent": "Voxera/1.0 (+https://voxera)",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                body = resp.read().decode("utf-8")
                data = json.loads(body)
            cu = (data.get("checkout_url") or "").strip()
            if cu:
                return (cu, "")
            msg = (data.get("message") or data.get("error") or "empty checkout_url").strip()
            return ("", msg)
        except urllib.error.HTTPError as e:
            msg = f"HTTP {e.code}"
            try:
                err_body = e.read().decode("utf-8", errors="replace")
                data = json.loads(err_body)
                detail = data.get("message") or data.get("error") or data.get("polar_detail")
                if isinstance(detail, (dict, list)):
                    detail = json.dumps(detail, ensure_ascii=False)[:500]
                elif detail:
                    msg = str(detail)[:500]
            except Exception:
                pass
            logger.warning("Polar checkout session HTTP error: %s %s", e.code, msg)
            return ("", msg)
        except Exception as e:
            logger.warning("Polar checkout session request failed: %s", e)
            return ("", str(e))

    # ------------------------------------------------------------------

    def _fetch_session_info(self, token: str) -> Tuple[bool, object]:
        """
        /auth/session に GET リクエストを送り、ユーザー情報を取得する。

        Returns:
            (success, AccountInfo | error_message)
        """
        data = None
        last_net = ""
        bases = iter_proxy_base_urls()
        for base_url in bases:
            url = f"{base_url.rstrip('/')}/auth/session"
            req = urllib.request.Request(
                url,
                method="GET",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json",
                    "User-Agent": "Voxera/1.0 (+https://voxera)",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    body = resp.read().decode("utf-8")
                    data = json.loads(body)
                break
            except urllib.error.HTTPError as e:
                try:
                    err_body = e.read().decode("utf-8", errors="replace")
                    err = json.loads(err_body).get("error", err_body[:200])
                except Exception:
                    err = f"HTTP {e.code}"
                logger.warning("Auth session HTTP error: %s", err)
                return False, err
            except Exception as e:
                last_net = str(e)
                logger.info("Auth session unreachable via %s: %s", base_url, e)
                continue
        if data is None:
            logger.warning("Auth session request failed (all bases): %s", last_net)
            return False, last_net or "network_error"

        user = data.get("user") or {}
        user_id = user.get("id") or ""
        email = user.get("email") or ""
        if not user_id:
            return False, "Invalid session: missing user_id"

        (
            plan_type,
            subscription_status,
            subscription_variant_id,
            subscription_renews_at,
            subscription_ends_at,
            customer_portal_url,
            last_billing_event,
        ) = _polar_only_account_fields_from_server(user)

        usage_top = data.get("api_usage_this_month")
        api_usage = usage_top if isinstance(usage_top, dict) else None

        udom_raw = user.get("usage_quota_day_of_month")
        usage_quota_day: Optional[int] = None
        if udom_raw is not None:
            try:
                d = int(udom_raw)
                if 1 <= d <= 31:
                    usage_quota_day = d
            except (TypeError, ValueError):
                pass
        created_at = (user.get("created_at") or "").strip()

        return True, AccountInfo(
            user_id=user_id,
            email=email,
            plan_type=plan_type,
            subscription_status=subscription_status,
            subscription_variant_id=subscription_variant_id,
            subscription_renews_at=subscription_renews_at,
            subscription_ends_at=subscription_ends_at,
            customer_portal_url=customer_portal_url,
            last_billing_event=last_billing_event,
            api_usage_this_month=api_usage,
            usage_quota_day_of_month=usage_quota_day,
            created_at=created_at,
        )


account_manager = AccountManager()

