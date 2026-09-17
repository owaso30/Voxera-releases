"""
クラウド同期モジュール

account_manager のセッショントークンで設定・辞書・履歴を Workers と同期する。
"""

import json
import logging
from typing import Any, Dict, List, Optional, Tuple

import urllib.request
import urllib.error

from .api_config import _get_proxy_url  # type: ignore[attr-defined]
from .account import account_manager

logger = logging.getLogger(__name__)

_UA = "Voxera/1.0 (+https://voxera)"


class SyncManager:
    def __init__(self):
        self._settings_version: int = 0
        self._dictionary_version: int = 0
        self._history_version: int = 0
        self._custom_instructions_version: int = 0
        self._usage_version: int = 0

    def _build_request(self, path: str, method: str = "GET", body: Optional[dict] = None):
        base_url = _get_proxy_url()
        url = f"{base_url}{path}"

        headers = {
            "Accept": "application/json",
            "User-Agent": _UA,
        }
        token = account_manager.session_token
        if token:
            headers["Authorization"] = f"Bearer {token}"

        data_bytes = None
        if body is not None:
            data_bytes = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"

        return urllib.request.Request(url, data=data_bytes, headers=headers, method=method)

    def _send(self, path: str, method: str = "GET", body: Optional[dict] = None) -> Tuple[bool, Any]:
        if not account_manager.is_logged_in:
            return False, "not_logged_in"

        req = self._build_request(path, method=method, body=body)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                text = resp.read().decode("utf-8")
                if not text:
                    return True, None
                return True, json.loads(text)
        except urllib.error.HTTPError as e:
            try:
                err_body = e.read().decode("utf-8", errors="replace")
                data = json.loads(err_body)
                msg = data.get("error", err_body[:200])
            except Exception:
                msg = f"HTTP {e.code}"
            logger.warning("Sync HTTP error (%s %s): %s", method, path, msg)
            return False, msg
        except Exception as e:
            logger.warning("Sync request failed (%s %s): %s", method, path, e)
            return False, str(e)

    def _bump_version(self, data: Any, attr: str) -> None:
        if isinstance(data, dict) and "version" in data:
            try:
                setattr(self, attr, int(data["version"]))
            except (TypeError, ValueError):
                pass

    # ---------- settings ----------

    def pull_settings(self) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        ok, data = self._send("/sync/settings", method="GET")
        if not ok:
            return False, None, str(data)
        if not isinstance(data, dict):
            return False, None, "invalid_response"

        self._settings_version = int(data.get("version") or 0)
        settings_data = data.get("data")
        if settings_data is None:
            return True, None, "no_remote_data"
        if not isinstance(settings_data, dict):
            return False, None, "invalid_settings_data"
        return True, settings_data, "ok"

    def push_settings(self, settings: Dict[str, Any]) -> Tuple[bool, str]:
        body = {"version": self._settings_version, "data": settings}
        ok, data = self._send("/sync/settings", method="PATCH", body=body)
        if not ok:
            return False, str(data)
        self._bump_version(data, "_settings_version")
        return True, "ok"

    # ---------- dictionary ----------

    def pull_dictionary(self) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        ok, data = self._send("/sync/dictionary", method="GET")
        if not ok:
            return False, None, str(data)
        if not isinstance(data, dict):
            return False, None, "invalid_response"

        self._dictionary_version = int(data.get("version") or 0)
        blob = data.get("data")
        if blob is None:
            return True, None, "no_remote_data"
        if not isinstance(blob, dict):
            return False, None, "invalid_dictionary_data"
        return True, blob, "ok"

    def push_dictionary(self, data: Dict[str, Any]) -> Tuple[bool, str]:
        body = {"version": self._dictionary_version, "data": data}
        ok, data = self._send("/sync/dictionary", method="PATCH", body=body)
        if not ok:
            return False, str(data)
        self._bump_version(data, "_dictionary_version")
        return True, "ok"

    # ---------- history ----------

    def pull_history(self) -> Tuple[bool, Optional[List[Any]], str]:
        ok, data = self._send("/sync/history", method="GET")
        if not ok:
            return False, None, str(data)
        if not isinstance(data, dict):
            return False, None, "invalid_response"

        self._history_version = int(data.get("version") or 0)
        blob = data.get("data")
        if blob is None:
            return True, None, "no_remote_data"
        if not isinstance(blob, list):
            return False, None, "invalid_history_data"
        return True, blob, "ok"

    def push_history(self, history: List[Dict[str, Any]]) -> Tuple[bool, str]:
        body = {"version": self._history_version, "data": history}
        ok, data = self._send("/sync/history", method="PATCH", body=body)
        if not ok:
            return False, str(data)
        self._bump_version(data, "_history_version")
        return True, "ok"

    # ---------- custom instructions ----------

    def pull_custom_instructions(self) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        ok, data = self._send("/sync/custom_instructions", method="GET")
        if not ok:
            return False, None, str(data)
        if not isinstance(data, dict):
            return False, None, "invalid_response"

        self._custom_instructions_version = int(data.get("version") or 0)
        blob = data.get("data")
        if blob is None:
            return True, None, "no_remote_data"
        if not isinstance(blob, dict):
            return False, None, "invalid_custom_instructions_data"
        return True, blob, "ok"

    def push_custom_instructions(self, data: Dict[str, Any]) -> Tuple[bool, str]:
        body = {"version": self._custom_instructions_version, "data": data}
        ok, data = self._send("/sync/custom_instructions", method="PATCH", body=body)
        if not ok:
            return False, str(data)
        self._bump_version(data, "_custom_instructions_version")
        return True, "ok"

    # ---------- usage (Free ワードクォータ) ----------

    def pull_usage(self) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        ok, data = self._send("/sync/usage", method="GET")
        if not ok:
            return False, None, str(data)
        if not isinstance(data, dict):
            return False, None, "invalid_response"

        self._usage_version = int(data.get("version") or 0)
        blob = data.get("data")
        if blob is None:
            return True, None, "no_remote_data"
        if not isinstance(blob, dict):
            return False, None, "invalid_usage_data"
        return True, blob, "ok"

    def push_usage(self, data: Dict[str, Any]) -> Tuple[bool, str]:
        """
        PATCH /sync/usage。Version conflict 時は 1 回だけ GET で揃えて再送する。
        """
        payload = data
        for attempt in range(2):
            body = {"version": self._usage_version, "data": payload}
            ok, resp = self._send("/sync/usage", method="PATCH", body=body)
            if ok:
                self._bump_version(resp, "_usage_version")
                return True, "ok"
            err = str(resp)
            if (
                attempt == 0
                and ("conflict" in err.lower() or "version" in err.lower())
                and account_manager.is_logged_in
            ):
                ok_p, udata, _ = self.pull_usage()
                if ok_p and udata is not None:
                    from core.license import license_manager

                    license_manager.apply_usage_from_cloud(udata)
                    payload = license_manager._usage_payload()
                continue
            return False, err
        return False, "push_usage_retry_exhausted"

    def reset_versions_on_logout(self) -> None:
        """サインアウト時: 他ユーザーの ETag/バージョンを残すと次回 PATCH で不整合の原因になるためリセット。"""
        self._settings_version = 0
        self._dictionary_version = 0
        self._history_version = 0
        self._custom_instructions_version = 0
        self._usage_version = 0

    # ---------- 起動時一括プル ----------

    def pull_all_from_cloud(self, history_manager: Any = None) -> Tuple[bool, str]:
        """
        設定・辞書・履歴をクラウドから取得し各マネージャのメモリに反映する（ローカル JSON は書かない）。
        """
        if not account_manager.is_logged_in:
            return False, "not_logged_in"
        # 非同期起動中にサインアウト／再ログインすると、古いトークンで取った結果を
        # 新セッションに適用する恐れがある。各適用前に同じトークンか検証する。
        pull_token = (account_manager.session_token or "").strip()
        if not pull_token:
            return False, "not_logged_in"

        def still_same_session() -> bool:
            t = (account_manager.session_token or "").strip()
            return bool(t) and t == pull_token

        from core.settings import settings_manager

        ok, remote_settings, msg = self.pull_settings()
        if not still_same_session():
            logger.info("Cloud pull: aborted after settings pull (session changed)")
            return True, "aborted_session_changed"
        if ok and remote_settings:
            settings_manager.apply_import_dict(remote_settings)
            logger.info("Cloud pull: settings applied (%s)", msg)
        elif not ok:
            logger.warning("Cloud pull: settings failed %s", msg)

        ok_d, ddata, msg_d = self.pull_dictionary()
        if not still_same_session():
            logger.info("Cloud pull: aborted after dictionary pull (session changed)")
            return True, "aborted_session_changed"
        if ok_d and ddata is not None:
            from core.dictionary import dictionary_manager

            dictionary_manager.apply_remote_pull_merged(ddata)
            logger.info("Cloud pull: dictionary applied (merged) (%s)", msg_d)
        elif not ok_d:
            logger.warning("Cloud pull: dictionary failed %s", msg_d)

        ok_h, hdata, msg_h = self.pull_history()
        if not still_same_session():
            logger.info("Cloud pull: aborted after history pull (session changed)")
            return True, "aborted_session_changed"
        if ok_h and hdata is not None:
            if not isinstance(hdata, list):
                hdata = []
            if history_manager is not None:
                history_manager.hydrate_from_cloud(hdata)
            logger.info("Cloud pull: history applied (%s entries, %s)", len(hdata), msg_h)
        elif not ok_h:
            logger.warning("Cloud pull: history failed %s", msg_h)

        ok_ci, cdata, msg_ci = self.pull_custom_instructions()
        if not still_same_session():
            logger.info("Cloud pull: aborted after custom-instructions pull (session changed)")
            return True, "aborted_session_changed"
        if ok_ci and cdata is not None:
            from core.custom_instructions import custom_instructions_manager

            custom_instructions_manager.apply_import_dict(cdata)
            logger.info("Cloud pull: custom instructions applied (%s)", msg_ci)
        elif not ok_ci:
            logger.warning("Cloud pull: custom instructions failed %s", msg_ci)

        ok_u, udata, msg_u = self.pull_usage()
        if not still_same_session():
            logger.info("Cloud pull: aborted after usage pull (session changed)")
            return True, "aborted_session_changed"
        if ok_u and udata is not None:
            from core.license import license_manager

            license_manager.apply_usage_from_cloud(udata)
            logger.info("Cloud pull: usage applied (%s)", msg_u)
        elif not ok_u:
            logger.warning("Cloud pull: usage failed %s", msg_u)

        return True, "ok"


sync_manager = SyncManager()
