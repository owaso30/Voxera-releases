"""アプリのデータ/ログ保存先を一元管理する。"""
from __future__ import annotations

import os
import sys


def get_app_root_dir() -> str:
    """
    アプリの「ルート」ディレクトリ。
    - 開発: リポジトリルート
    - 通常のユーザー EXE: EXE と同じフォルダ（…\\Programs\\Voxera 等）
    デスクトップシェルが起動する Python エンジン向けに ``VOXERA_APP_ROOT`` が渡された場合は
    原則それを使う（frozen か否かに関わらず同一データを共有する）。
    """
    env_root = (os.environ.get("VOXERA_APP_ROOT") or "").strip()
    if env_root:
        abspath = os.path.abspath(env_root)
        # Shell が `app.getAppPath()`（...app.asar ファイル）を渡すと makedirs できない
        if not (getattr(sys, "frozen", False) and abspath.lower().endswith(".asar")):
            return abspath
        # 以下の frozen 分岐へ

    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        return exe_dir
    return os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def get_data_dir() -> str:
    """settings.json 等を置く data フォルダ（存在しなければ作成）。"""
    d = os.path.join(get_app_root_dir(), "data")
    os.makedirs(d, exist_ok=True)
    return d


def get_log_dir() -> str:
    """
    voxera.log 用ディレクトリ。必ず ``get_app_root_dir()`` 配下の ``Logs`` に統一する。

    以前: frozen/非frozen で戻り先の条件が分かれており、
    Shell が常に付与する ``VOXERA_APP_ROOT``（ユーザーデータ）と **不一致** になっていた。

    - 凍結版: ``<get_app_root_dir()>\\Logs``（portable 単体 EXE では ``<exe 直下>\\Logs`` になる）
    - 開発: リポジトリルート（``engine_main.py`` がある場所）
    """
    if not getattr(sys, "frozen", False):
        return os.path.abspath(
            os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."),
        )
    d = os.path.join(get_app_root_dir(), "Logs")
    os.makedirs(d, exist_ok=True)
    return d
