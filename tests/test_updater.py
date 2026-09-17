"""core/updater.py のテスト"""

from unittest.mock import MagicMock, patch

from core.updater import (
    _pick_windows_installer_asset,
    check_for_update,
    get_app_version,
)


def test_get_app_version():
    v = get_app_version()
    assert isinstance(v, str) and len(v) > 0


def test_check_for_update_newer_version():
    # APP_VERSION より新しいタグであること（APP_VERSION が上がると同値になり has_update が False になる）
    fake_json = {
        'tag_name': 'v2.1.0',
        'html_url': 'https://github.com/owaso30/Voxera-releases/releases/tag/v2.1.0',
        'body': 'Notes here',
        'assets': [],
    }
    results = {}

    def callback(has_update, version, primary, notes, err, gh_url):
        results['has_update'] = has_update
        results['version'] = version
        results['primary'] = primary
        results['notes'] = notes
        results['err'] = err
        results['gh_url'] = gh_url

    class FakeResp:
        def read(self):
            import json

            return json.dumps(fake_json).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    with patch('core.updater.request.urlopen', return_value=FakeResp()):
        with patch(
            'core.updater.threading.Thread',
            side_effect=lambda target, daemon=True: MagicMock(start=lambda: target()),
        ):
            check_for_update(callback=callback)

    assert results['has_update'] is True
    assert results['version'] == '2.1.0'
    assert results['gh_url'] == fake_json['html_url']
    assert results['notes'] == 'Notes here'
    assert results['err'] == ''
    # 非 MSIX / 非 frozen では primary は GitHub リリース
    assert results['primary'] == fake_json['html_url']


def test_check_for_update_up_to_date():
    from core import updater as u

    cur = u.APP_VERSION
    fake_json = {
        'tag_name': f'v{cur}',
        'html_url': 'https://github.com/x/releases/tag/v' + cur,
        'body': '',
        'assets': [],
    }
    results = {}

    def callback(has_update, version, primary, notes, err, gh_url):
        results['has_update'] = has_update

    class FakeResp:
        def read(self):
            import json

            return json.dumps(fake_json).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    with patch('core.updater.request.urlopen', return_value=FakeResp()):
        with patch(
            'core.updater.threading.Thread',
            side_effect=lambda target, daemon=True: MagicMock(start=lambda: target()),
        ):
            check_for_update(callback=callback)

    assert results['has_update'] is False


def test_pick_windows_installer_asset_prefers_setup():
    assets = [
        {
            'name': 'Voxera-portable.exe',
            'browser_download_url': 'https://example.com/Voxera-portable.exe',
        },
        {
            'name': 'VoxeraSetup-2.0.2.exe',
            'browser_download_url': 'https://example.com/VoxeraSetup-2.0.2.exe',
        },
    ]
    picked = _pick_windows_installer_asset(assets)
    assert picked == 'https://example.com/VoxeraSetup-2.0.2.exe'


def test_pick_windows_installer_asset_falls_back_to_any_exe():
    assets = [
        {
            'name': 'Voxera-portable.exe',
            'browser_download_url': 'https://example.com/Voxera-portable.exe',
        }
    ]
    picked = _pick_windows_installer_asset(assets)
    assert picked == 'https://example.com/Voxera-portable.exe'
