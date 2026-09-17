"""
GitHub Releases（Voxera-releases）で新バージョンを検知し、案内用 URL を返す。
"""
from __future__ import annotations

import logging
import sys
import threading
from urllib import error, request
import json

logger = logging.getLogger(__name__)

APP_VERSION = '1.0.0'
GITHUB_REPO = 'owaso30/Voxera-releases'
RELEASES_URL = f'https://api.github.com/repos/{GITHUB_REPO}/releases/latest'


def get_app_version() -> str:
    return APP_VERSION


def _pick_windows_installer_asset(assets: list[dict]) -> str:
    """GitHub release assets から Windows 向け installer exe を優先して選ぶ。"""
    if not isinstance(assets, list):
        return ''
    for a in assets:
        name = str((a or {}).get('name', '')).lower()
        url = str((a or {}).get('browser_download_url', '')).strip()
        if (
            url
            and name.endswith('.exe')
            and any(k in name for k in ('setup', 'install', 'installer'))
        ):
            return url
    for a in assets:
        name = str((a or {}).get('name', '')).lower()
        url = str((a or {}).get('browser_download_url', '')).strip()
        if url and name.endswith('.exe'):
            return url
    return ''


def _primary_action_url(release_html_url: str, assets: list[dict]) -> str:
    """更新導線の優先 URL を返す（Windows は Setup.exe を優先）。"""
    from core.platform import IS_WINDOWS

    if IS_WINDOWS and getattr(sys, 'frozen', False):
        exe_url = _pick_windows_installer_asset(assets)
        if exe_url:
            return exe_url
    return release_html_url or ''


def check_for_update(callback=None):
    """
    バックグラウンドで最新リリースを確認する。

    callback(has_update, latest_version, primary_url, release_notes, error_msg, github_release_url)
      primary_url     … 「更新を進める」先（Windows は Setup.exe 優先、それ以外は GitHub リリース）
      github_release_url … 常に当該リリースの GitHub ページ（ノート閲覧用）
    """

    def _worker():
        try:
            req = request.Request(
                RELEASES_URL,
                headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'Voxera'},
            )
            with request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode('utf-8'))

            tag = data.get('tag_name', '').lstrip('v')
            html_url = data.get('html_url', '') or ''
            body = data.get('body', '') or ''
            assets = data.get('assets', []) or []

            if not tag:
                if callback:
                    callback(False, APP_VERSION, '', '', '', '')
                return

            has_update = _version_compare(tag, APP_VERSION) > 0
            primary = _primary_action_url(html_url, assets) if has_update else ''
            if callback:
                callback(has_update, tag, primary, body, '', html_url)
        except error.URLError as e:
            logger.warning('Update check failed: %s', e)
            if callback:
                callback(False, '', '', '', str(e), '')
        except Exception as e:
            logger.warning('Update check error: %s', e)
            if callback:
                callback(False, '', '', '', str(e), '')

    threading.Thread(target=_worker, daemon=True).start()


def _version_compare(a: str, b: str) -> int:
    def parts(v):
        return [int(x) for x in v.split('.') if x.isdigit()]

    pa, pb = parts(a), parts(b)
    for x, y in zip(pa, pb):
        if x != y:
            return x - y
    return len(pa) - len(pb)
