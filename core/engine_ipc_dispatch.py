"""Electron からの JSONL IPC コマンドを処理する。契約（cmd / reply）は変えない。"""
from __future__ import annotations

import logging
import os
import threading
from typing import Any, Callable

from core.account import account_manager
from core.custom_instructions import custom_instructions_manager
from core.dictionary import dictionary_manager
from core.engine_ipc import emit_event, emit_reply
from core.license import license_manager
from core.settings import settings_manager
from core.sync import sync_manager
from core.updater import check_for_update

logger = logging.getLogger(__name__)


class EngineIpcContext:
    """IPC ハンドラが触る実行時オブジェクト。"""

    def __init__(
        self,
        *,
        history_manager: Any,
        audio_recorder: Any,
        hotkey_mgr: Any,
        ui: Any,
        stop_stdin: threading.Event,
        update_transcriber_settings: Callable[[], None],
        register_hotkeys: Callable[[], None],
        hotkey_display: Callable[[], str],
        set_hotkey_capture: Callable[[bool], None] | None = None,
    ) -> None:
        self.history_manager = history_manager
        self.audio_recorder = audio_recorder
        self.hotkey_mgr = hotkey_mgr
        self.ui = ui
        self.stop_stdin = stop_stdin
        self.update_transcriber_settings = update_transcriber_settings
        self.register_hotkeys = register_hotkeys
        self.hotkey_display = hotkey_display
        self.set_hotkey_capture = set_hotkey_capture


def handle_ipc(ctx: EngineIpcContext, msg: dict[str, Any]) -> None:
    cmd = msg.get("cmd")
    rid = msg.get("id")
    history_manager = ctx.history_manager
    audio_recorder = ctx.audio_recorder
    hotkey_mgr = ctx.hotkey_mgr
    ui = ctx.ui

    if cmd == "ping":
        emit_reply(rid, True, {"pong": True})
        return
    if cmd == "shutdown":
        ctx.stop_stdin.set()
        hotkey_mgr.unregister_all()
        audio_recorder.cleanup()
        emit_reply(rid, True, {})
        os._exit(0)  # noqa: S404
    if cmd == "set_hotkey_capture":
        active = bool(msg.get("active"))
        if ctx.set_hotkey_capture is not None:
            ctx.set_hotkey_capture(active)
        emit_reply(rid, True, {"active": active})
        return
    if cmd == "reload_settings":
        skip_cloud = bool(msg.get("skip_cloud_pull"))
        if account_manager.is_logged_in and not skip_cloud:
            sync_manager.pull_all_from_cloud(history_manager=history_manager)
        ctx.update_transcriber_settings()
        ctx.register_hotkeys()
        ui.set_hotkey_label_fn(ctx.hotkey_display)
        emit_reply(rid, True, {})
        return
    if cmd == "logout_account":
        account_manager.logout()
        emit_reply(rid, True, {})
        return
    if cmd == "patch_settings":
        data = msg.get("data")
        if not isinstance(data, dict):
            emit_reply(rid, False, error="invalid data")
            return
        merged = {**settings_manager.settings, **data}
        settings_manager.apply_import_dict(merged)
        settings_manager.save()
        ctx.update_transcriber_settings()
        ctx.register_hotkeys()
        ui.set_hotkey_label_fn(ctx.hotkey_display)
        emit_reply(rid, True, {})
        return
    if cmd == "data_export":
        kind = msg.get("kind")
        if kind == "settings":
            emit_reply(rid, True, dict(settings_manager.settings))
        elif kind == "dictionary":
            emit_reply(rid, True, dictionary_manager.to_sync_payload())
        elif kind == "history":
            emit_reply(rid, True, list(history_manager.history))
        elif kind == "account":
            emit_reply(rid, True, account_manager.to_ui_json())
        elif kind == "custom_instructions":
            emit_reply(rid, True, custom_instructions_manager.to_export_dict())
        else:
            emit_reply(rid, False, error="unknown_export_kind")
        return
    if cmd == "data_import":
        kind = msg.get("kind")
        raw = msg.get("data")
        if kind == "settings":
            if not isinstance(raw, dict):
                emit_reply(rid, False, error="invalid data")
                return
            settings_manager.apply_import_dict(raw)
            settings_manager.save()
            # UI 経由の settings 保存でも、転写言語やホットキーを即時反映する。
            ctx.update_transcriber_settings()
            ctx.register_hotkeys()
            ui.set_hotkey_label_fn(ctx.hotkey_display)
        elif kind == "dictionary":
            if not isinstance(raw, dict):
                emit_reply(rid, False, error="invalid data")
                return
            dictionary_manager.apply_import_dict(raw)
            dictionary_manager.save()
        elif kind == "history":
            if not isinstance(raw, list):
                emit_reply(rid, False, error="invalid data")
                return
            history_manager.hydrate_from_cloud(raw)
            history_manager.save()
        elif kind == "account":
            if not isinstance(raw, dict):
                emit_reply(rid, False, error="invalid data")
                return
            tok = (raw.get("session_token") or "").strip()
            if tok:
                ok_t, err_t = account_manager.set_session_token(tok)
                if not ok_t:
                    emit_reply(rid, False, error=str(err_t))
                    return
            else:
                account_manager.logout()
        elif kind == "custom_instructions":
            if not isinstance(raw, dict):
                emit_reply(rid, False, error="invalid data")
                return
            custom_instructions_manager.apply_import_dict(raw)
            custom_instructions_manager.save()
        else:
            emit_reply(rid, False, error="unknown_import_kind")
            return
        emit_reply(rid, True, {})
        return
    if cmd == "oauth_login":
        prov_raw = msg.get("provider")
        provider = (
            str(prov_raw).strip().lower()
            if prov_raw is not None
            else "google"
        )
        if provider not in ("google", "microsoft"):
            emit_reply(rid, False, error="invalid oauth provider")
            return

        def _run() -> None:
            from core.oauth_login import login_with_oauth_one_click

            try:
                ok, out_msg = login_with_oauth_one_click(provider)
            except Exception as e:  # noqa: BLE001
                logger.exception("oauth_login: %s", e)
                ok, out_msg = False, str(e)
            if ok:
                # ワード枠: set_session 内の _pull_usage_to_align_sync_version ですでに /sync/usage GET 済み
                # 全体の pull_all_from_cloud は従来どおり非同期（応答遅延を防ぐ）
                emit_reply(rid, True, {"message": out_msg})
                emit_event({"event": "notify_data_changed", "file": "account"})

                if account_manager.is_logged_in:

                    def _post_login_pull() -> None:
                        try:
                            sync_manager.pull_all_from_cloud(
                                history_manager=history_manager,
                            )
                        except Exception as e:  # noqa: BLE001
                            logger.warning("post-login cloud pull: %s", e)

                    threading.Thread(target=_post_login_pull, daemon=True).start()
            else:
                emit_reply(rid, False, error=out_msg)

        threading.Thread(target=_run, daemon=True).start()
        return
    if cmd == "account_refresh":

        def _ref() -> None:
            ok, out_msg = account_manager.refresh_session()
            emit_reply(rid, ok, {"message": out_msg})
            if ok:
                emit_event({"event": "notify_data_changed", "file": "account"})

        threading.Thread(target=_ref, daemon=True).start()
        return
    if cmd == "polar_portal":

        def _portal() -> None:
            url, fb = account_manager.fetch_polar_portal_session_url()
            chosen = url or fb
            emit_reply(rid, bool(chosen), {"url": chosen})

        threading.Thread(target=_portal, daemon=True).start()
        return
    if cmd == "polar_checkout":

        def _checkout() -> None:
            checkout_url, err_msg = account_manager.fetch_polar_checkout_session_url()
            if checkout_url:
                emit_reply(rid, True, {"url": checkout_url})
            else:
                emit_reply(rid, False, error=err_msg or "checkout_failed")

        threading.Thread(target=_checkout, daemon=True).start()
        return
    if cmd == "usage_stats":
        try:
            snap = license_manager.get_usage_snapshot()
            emit_reply(rid, True, snap)
        except Exception as e:  # noqa: BLE001
            emit_reply(rid, False, error=str(e))
        return
    if cmd == "check_update":
        done = threading.Event()
        box: dict[str, object] = {}

        def cb(
            has_update: bool,
            version: str,
            primary_url: str,
            release_notes: str,
            err_msg: str,
            gh_url: str,
        ) -> None:
            box["has_update"] = has_update
            box["version"] = version
            box["primary_url"] = primary_url
            box["release_notes"] = release_notes
            box["error"] = err_msg
            box["github_url"] = gh_url
            done.set()

        check_for_update(cb)
        if not done.wait(timeout=25.0):
            emit_reply(rid, False, error="update_check_timeout")
            return
        emit_reply(rid, True, box)
        return
    emit_reply(rid, False, error=f"unknown_cmd:{cmd}")


def start_cloud_pull_on_startup(
    history_manager: Any,
    *,
    on_done: Callable[[], None] | None = None,
) -> None:
    """ログイン時にクラウド同期をバックグラウンドで実行する。

    メインスレッドで ``done.wait`` すると stdin IPC が始まるまで Settings が
    タイムアウトするため、ブロックしない。完了後は on_done でホットキー等を再適用する。
    """
    if not account_manager.is_logged_in:
        return

    def _sync_cloud() -> None:
        ok = False
        try:
            ok, _msg = sync_manager.pull_all_from_cloud(history_manager=history_manager)
        except Exception as e:  # noqa: BLE001
            logger.warning("Cloud pull on startup: %s", e)
        if ok and on_done:
            try:
                on_done()
            except Exception as e:  # noqa: BLE001
                logger.warning("startup sync on_done: %s", e)
        if ok:
            for fname in ("settings", "dictionary", "history", "custom_instructions"):
                try:
                    emit_event({"event": "notify_data_changed", "file": fname})
                except Exception:
                    pass

    threading.Thread(target=_sync_cloud, daemon=True).start()
