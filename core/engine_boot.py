"""エンジン起動時のロギングと stdin 初期化。

stdout は JSONL IPC 専用のため、core モジュール import より先に
stderr / ファイルへログを出す。engine_main がこのモジュールを最初に import する。
"""
from __future__ import annotations

import io
import logging
import os
import sys
from logging.handlers import RotatingFileHandler

from core.app_paths import get_data_dir, get_log_dir

_log_datefmt = "%Y-%m-%d %H:%M:%S"
_console_fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_file_fmt = "%(asctime)s [%(levelname)s] %(message)s"

ready = False
_file_log_path = ""


def _reconfigure_stdin_utf8() -> None:
    """親（シェル）が送る JSON Lines は UTF-8。Windows ではパイプ stdin が cp932 になり誤解釈されることがある。"""
    try:
        enc = (getattr(sys.stdin, "encoding", None) or "").lower().replace("-", "")
        if enc in ("utf8", "utf_8"):
            return
        buf = getattr(sys.stdin, "buffer", None)
        if buf is None:
            return
        sys.stdin = io.TextIOWrapper(
            buf,
            encoding="utf-8",
            errors="replace",
            line_buffering=True,
        )
    except Exception:
        pass


def ensure_engine_boot() -> None:
    """ロギングと stdin を一度だけ初期化する。"""
    global ready, _file_log_path
    if ready:
        return

    logging.basicConfig(
        level=logging.INFO,
        format=_console_fmt,
        datefmt=_log_datefmt,
        stream=sys.stderr,
    )

    _file_log_path = os.path.join(get_log_dir(), "voxera.log")
    try:
        _file_handler = RotatingFileHandler(
            _file_log_path,
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        _file_handler.setFormatter(logging.Formatter(_file_fmt, datefmt=_log_datefmt))
        # voxera.log には WARNING 以上のみ（INFO は stderr のみ。大量の通常転写はファイルに出さない）
        _file_handler.setLevel(logging.WARNING)
        logging.getLogger().addHandler(_file_handler)
    except OSError as e:
        print(
            f"voxera: voxera.log not opened ({e!r}); target was {_file_log_path!r}",
            file=sys.stderr,
        )

    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    logger = logging.getLogger(__name__)
    try:
        logger.info(
            "voxera engine: VOXERA_APP_ROOT=%r data_dir=%r log_file=%r",
            ((os.environ.get("VOXERA_APP_ROOT") or "").strip() or None),
            get_data_dir(),
            _file_log_path,
        )
    except OSError as e:
        logger.warning("Could not resolve or create data path for log line: %s", e)

    _reconfigure_stdin_utf8()
    ready = True


ensure_engine_boot()
