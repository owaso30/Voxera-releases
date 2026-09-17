"""core/app_paths.py のテスト（開発環境・非 frozen）"""
import os

from core import app_paths


def test_get_app_root_dir_points_to_repo_root():
    root = app_paths.get_app_root_dir()
    assert os.path.isfile(os.path.join(root, "engine_main.py"))


def test_get_data_dir_is_under_root():
    d = app_paths.get_data_dir()
    assert os.path.basename(os.path.normpath(d)) == "data"
    assert os.path.isdir(d)


def test_get_log_dir_is_repo_root_when_not_frozen():
    log_dir = app_paths.get_log_dir()
    assert os.path.isfile(os.path.join(log_dir, "engine_main.py"))

