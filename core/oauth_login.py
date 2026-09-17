"""
ワンクリックログイン（Google / Microsoft OAuth + ローカルコールバック）

1) ローカルで一時 HTTP サーバーを起動し callback を待ち受け
2) Workers の /auth/{google|microsoft}/start に redirect_uri を渡してブラウザを開く
3) IdP がローカル callback に code/state を返す
4) 同一リクエスト内で Workers の /auth/.../exchange → session_token → /auth/session（set_session_token）
   を完了してからブラウザに本文を返す（先に HTTP だけ成功させると審査で「ページ成功・アプリ未ログイン」になり得る）
"""

from __future__ import annotations

import json
import logging
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import socket
from typing import Optional, Tuple, Any
from urllib.parse import urlparse, parse_qs, urlencode
import urllib.request
import urllib.error

from core.api_config import iter_proxy_base_urls  # type: ignore[attr-defined]
from core.account import account_manager

logger = logging.getLogger(__name__)

OAUTH_CALLBACK_HOST = "127.0.0.1"
OAUTH_CALLBACK_PORT = 53219
OAUTH_CALLBACK_PATH = "/callback"


class _OAuthHTTPServer(ThreadingHTTPServer):
    """
    HTTP/1.1 keep-alive で `handle_request()` がコネクションを抱え込み、
    2 回目以降のサインインでブラウザのコールバックを取りこぼすのを避けるため、
    マルチスレッド HTTPServer を使う（リクエスト毎にハンドラを別スレッド処理）。
    """
    allow_reuse_address = True
    daemon_threads = True


class _OAuthCallbackHandler(BaseHTTPRequestHandler):
    server_version = "VoxeraOAuth/1.0"
    # HTTP/1.0 にして keep-alive を切る（コールバック 1 回限りなので不要）。
    # これにより do_GET 直後に接続が閉じ、ブラウザは新規接続で次の OAuth に確実に到達する。
    protocol_version = "HTTP/1.0"

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        norm_path = parsed.path.rstrip("/") or "/"
        expected = OAUTH_CALLBACK_PATH.rstrip("/") or "/"
        if norm_path != expected:
            self.send_error(404, "Not Found")
            return
        # 同一 callback の再送/重複到達（ブラウザ再試行など）で
        # 先に確定した結果を後続リクエストが上書きしないようにする。
        lock = getattr(self.server, "oauth_lock", None)
        if lock is None:
            # 退避（本来は login_with_oauth_one_click で必ずセットされる）
            lock = threading.Lock()
        with lock:
            already = getattr(self.server, "oauth_result", None)
            if already and already.get("finished"):
                body = "Voxera: このログインリクエストは既に処理済みです。".encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
                return

            if getattr(self.server, "oauth_processing", False):
                body = "Voxera: ログインを処理中です。アプリに戻ってください。".encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
                return

        params = parse_qs(parsed.query)
        code = (params.get("code") or [""])[0]
        state = (params.get("state") or [""])[0]
        error = (params.get("error") or [""])[0]

        # 空の code/state かつ error もないリクエストは、ブラウザの先読み等で先に届くことがある。
        # ここで oauth_result を埋めると本物のリダイレクト前にループが終わり、
        # ブラウザだけ「成功」表示・アプリは未ログインになる（Store 10.1.2.10 の再現）。
        if not error:
            if not code.strip() or not state.strip():
                msg = (
                    "Incomplete OAuth redirect (waiting for authorization). "
                    "If this page stays here, complete sign-in in the browser tab that opened."
                ).encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(msg)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(msg)
                return

        if error:
            self.server.oauth_result = {  # type: ignore[attr-defined]
                "finished": True,
                "ok": False,
                "error_message": f"oauth_error:{error}",
                "message": "",
            }
            setattr(self.server, "oauth_processing", False)
            body = f"Voxera: ログインに失敗しました: {error}".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
            self.send_header("Pragma", "no-cache")
            self.end_headers()
            self.wfile.write(body)
            return

        provider = (getattr(self.server, "oauth_provider", None) or "google").strip().lower()
        redirect_uri = (getattr(self.server, "oauth_redirect_uri", None) or "").strip()
        if provider not in ("google", "microsoft") or not redirect_uri:
            self.server.oauth_result = {  # type: ignore[attr-defined]
                "finished": True,
                "ok": False,
                "error_message": "oauth_internal_misconfigured",
                "message": "",
            }
            err = (
                "Voxera: 内部設定エラーです。アプリを再起動して再度お試しください。"
            ).encode("utf-8")
            self.send_response(500)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(err)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(err)
            return

        # ブラウザの「成功」を token 取得・セッション確定**後**に返す。
        # 先に HTTP だけ成功させてから exchange に進むと、失敗時に Store 審査で
        # 「ページは成功・アプリは未ログイン」になる。
        try:
            with lock:
                # ここで処理開始を確定させて、並列 callback が exchange を多重実行しないようにする。
                self.server.oauth_processing = True  # type: ignore[attr-defined]
            ex_ok, tok_or_err = _exchange_code_for_session_token(
                provider=provider,
                code=code,
                state=state,
                redirect_uri=redirect_uri,
            )
            if not ex_ok:
                err_txt = str(tok_or_err)
                logger.warning("OAuth exchange failed: %s", err_txt[:500])
                self.server.oauth_result = {  # type: ignore[attr-defined]
                    "finished": True,
                    "ok": False,
                    "error_message": err_txt,
                    "message": "",
                }
                setattr(self.server, "oauth_processing", False)
                body = (
                    "Voxera: ログイン処理に失敗しました（サーバー連携）。"
                    "アプリに戻り、時間をおいて再度お試しください。\n"
                    f"[{err_txt[:400]}]"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                self.send_header("Pragma", "no-cache")
                self.end_headers()
                self.wfile.write(body)
                return

            sess_ok, sess_msg = account_manager.set_session_token(str(tok_or_err))
            if not sess_ok:
                logger.warning("set_session_token after exchange failed: %s", sess_msg)
                self.server.oauth_result = {  # type: ignore[attr-defined]
                    "finished": True,
                    "ok": False,
                    "error_message": str(sess_msg),
                    "message": "",
                }
                setattr(self.server, "oauth_processing", False)
                body = (
                    "Voxera: セッションの確定に失敗しました。"
                    "アプリに戻り、時間をおいて再度お試しください。\n"
                    f"[{str(sess_msg)[:400]}]"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                self.send_header("Pragma", "no-cache")
                self.end_headers()
                self.wfile.write(body)
                return

            self.server.oauth_result = {  # type: ignore[attr-defined]
                "finished": True,
                "ok": True,
                "error_message": "",
                "message": sess_msg,
            }
            setattr(self.server, "oauth_processing", False)
            ok_body = "Voxera: ログインを受け付けました。アプリに戻ってください。"
            raw = ok_body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
            self.send_header("Pragma", "no-cache")
            self.end_headers()
            self.wfile.write(raw)
        except Exception as e:  # noqa: BLE001
            logger.exception("OAuth callback processing failed")
            self.server.oauth_result = {  # type: ignore[attr-defined]
                "finished": True,
                "ok": False,
                "error_message": str(e),
                "message": "",
            }
            setattr(self.server, "oauth_processing", False)
            err = (
                f"Voxera: ログイン処理中にエラーが発生しました: {str(e)[:300]}"
            ).encode("utf-8")
            self.send_response(500)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(err)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(err)

    def log_message(self, format, *args):  # noqa: A003
        # ノイズを抑える
        logger.debug("OAuth callback: " + format, *args)


def _rank_proxy_bases_for_oauth_start(timeout_sec: float = 2.5) -> list[str]:
    """
    OAuth 開始 URL 候補を、到達可能性の高い順に返す。
    - /health が通った URL を先頭側へ
    - 不通でも候補からは外さない（環境差で auth path のみ通る場合があるため）
    """
    bases = iter_proxy_base_urls()
    if not bases:
        return ["https://voxera-api.owaso.workers.dev"]
    reachable: list[str] = []
    unreachable: list[str] = []
    for base in bases:
        h = f"{base.rstrip('/')}/health"
        try:
            req = urllib.request.Request(h, method="GET")
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                if resp.status == 200:
                    reachable.append(base)
                else:
                    unreachable.append(base)
        except Exception:
            unreachable.append(base)
    ranked = reachable + [u for u in unreachable if u not in reachable]
    if not reachable:
        logger.warning("No proxy /health reachable; fallback order=%s", ranked)
    return ranked


def _cleanup_oauth_httpd(httpd: Any, thread: Optional[threading.Thread]) -> None:
    """
    コールバック用 HTTPServer のソケットを解放する。閉じないとポートが残り、
    同じセッション内の 2 回目以降のサインインで bind 失敗やコールバック不整合の原因になる。
    """
    if thread is not None:
        try:
            thread.join(timeout=5.0)
        except Exception:  # noqa: BLE001
            pass
    try:
        httpd.server_close()
    except OSError:
        pass


def login_with_oauth_one_click(provider: str = "google", timeout_sec: int = 120) -> Tuple[bool, str]:
    """
    ワンクリックログインを開始する。provider は "google" / "microsoft"。
    成功すると account_manager に session_token が保存される。
    """
    p = (provider or "google").strip().lower()
    if p not in ("google", "microsoft"):
        return False, "invalid_oauth_provider"

    httpd: Optional[_OAuthHTTPServer] = None
    thread: Optional[threading.Thread] = None
    try:
        # 1) ローカル callback サーバ起動（固定ポート）
        try:
            httpd = _OAuthHTTPServer(
                (OAUTH_CALLBACK_HOST, OAUTH_CALLBACK_PORT), _OAuthCallbackHandler
            )
        except OSError as e:
            if isinstance(e, socket.error) or getattr(e, "errno", None) in (98, 10048):
                return False, f"callback_port_in_use:{OAUTH_CALLBACK_PORT}"
            return False, f"callback_bind_failed:{e}"

        redirect_uri = f"http://{OAUTH_CALLBACK_HOST}:{OAUTH_CALLBACK_PORT}{OAUTH_CALLBACK_PATH}"
        httpd.oauth_result = None  # type: ignore[attr-defined]
        httpd.oauth_lock = threading.Lock()  # type: ignore[attr-defined]
        httpd.oauth_processing = False  # type: ignore[attr-defined]
        httpd.oauth_provider = p  # type: ignore[attr-defined]
        httpd.oauth_redirect_uri = redirect_uri  # type: ignore[attr-defined]

        def _serve() -> None:
            try:
                # ブラウザの余計なリクエストで 1 回で終わらないよう、結果が付くまで待ち受ける
                httpd.timeout = 2.0  # type: ignore[union-attr]
                while True:
                    r = getattr(httpd, "oauth_result", None)  # type: ignore[union-attr]
                    if r and r.get("finished"):
                        break
                    httpd.handle_request()  # type: ignore[union-attr]
            except Exception as e:  # noqa: BLE001
                logger.warning("OAuth callback server error: %s", e)

        thread = threading.Thread(target=_serve, daemon=True)
        thread.start()

        time.sleep(0.15)

        # 2) ブラウザで /auth/{provider}/start を開く
        # 中国ネットワーク等で先頭ドメインが不通なケースに備え、候補を段階的に再試行する。
        deadline = time.time() + timeout_sec
        bases = _rank_proxy_bases_for_oauth_start()
        if not bases:
            bases = ["https://voxera-api.owaso.workers.dev"]
        per_try_max = 35.0
        for i, base_url in enumerate(bases):
            start_url = f"{base_url.rstrip('/')}/auth/{p}/start?{urlencode({'redirect_uri': redirect_uri})}"
            logger.info("OAuth start attempt %d/%d via %s", i + 1, len(bases), base_url)
            webbrowser.open(start_url)
            try_until = min(deadline, time.time() + per_try_max)
            while time.time() < try_until:
                result = getattr(httpd, "oauth_result", None)
                if result and result.get("finished"):
                    break
                time.sleep(0.1)
            result = getattr(httpd, "oauth_result", None)
            if result and result.get("finished"):
                break
            if time.time() >= deadline:
                break

        result = getattr(httpd, "oauth_result", None)
        if not result or not result.get("finished"):
            return False, "timeout_waiting_for_callback"
        if result.get("ok"):
            return True, str(result.get("message") or "ok")
        return False, str(result.get("error_message") or "oauth_failed")
    finally:
        if httpd is not None:
            _cleanup_oauth_httpd(httpd, thread)


def login_with_google_one_click(timeout_sec: int = 120) -> Tuple[bool, str]:
    """後方互換: Google のみ。"""
    return login_with_oauth_one_click("google", timeout_sec)


def _exchange_code_for_session_token(
    *, provider: str, code: str, state: str, redirect_uri: str
) -> Tuple[bool, str]:
    prov = provider if provider in ("google", "microsoft") else "google"
    body = json.dumps({"code": code, "state": state, "redirect_uri": redirect_uri}).encode("utf-8")
    last_conn_err = "no_proxy_url"
    for base_url in iter_proxy_base_urls():
        url = f"{base_url.rstrip('/')}/auth/{prov}/exchange"
        req = urllib.request.Request(
            url,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "Voxera/1.0 (+https://voxera)",
            },
            data=body,
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                err_body = e.read().decode("utf-8", errors="replace")
                j = json.loads(err_body) if err_body else {}
                err = j.get("error") or j.get("message") or err_body[:200]
                hint = j.get("hint") or ""
                detail = j.get("detail") or ""
                if isinstance(hint, (dict, list)):
                    hint = json.dumps(hint, ensure_ascii=False)[:500]
                if isinstance(detail, (dict, list)):
                    detail = json.dumps(detail, ensure_ascii=False)[:500]
                hint_s = str(hint).strip()
                detail_s = str(detail).strip()
                if hint_s and detail_s:
                    msg = f"{err} | {hint_s} | {detail_s}"
                elif hint_s:
                    msg = f"{err} | {hint_s}"
                elif detail_s:
                    msg = f"{err} | {detail_s}"
                else:
                    msg = str(err)
            except Exception:
                msg = f"HTTP {e.code} | {str(getattr(e, 'reason', '')).strip()}"[:500]
            return False, msg
        except Exception as e:
            last_conn_err = str(e)
            logger.info("OAuth exchange unreachable via %s: %s", base_url, e)
            continue

        token = data.get("session_token")
        if not token:
            return False, "no_session_token"
        return True, token
    return False, last_conn_err

