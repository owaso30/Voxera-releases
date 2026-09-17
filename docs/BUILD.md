# Voxera ビルド手順（Windows）

このドキュメントは、配布用ビルドに必要な最小手順だけを記載する。

## 1. 前提

- Node.js / npm
- Python 3.10+
- Inno Setup 6

初回のみ:

```powershell
python -m venv venv
.\venv\Scripts\pip.exe install -r requirements.txt
npm install
npm install --prefix desktop-electron
```

## 2. バージョンを揃える

リリース前に、次のバージョンを同じ値にする（例: `1.0.0`）。

- `core/updater.py` の `APP_VERSION`
- `desktop-electron/package.json` の `version`
- `installer/Voxera.iss` の `#define MyAppVersion`

## 3. 配布用ビルド

```powershell
npm run build:windows-installer
```

上記が使えない場合:

```powershell
.\scripts\build_windows_installer.ps1
```

## 4. 生成物

- `installer/output/Voxera-Setup-<version>.exe`
- `desktop-electron/release/win-unpacked/Voxera.exe`

## 5. リリース反映

GitHub Releases への反映手順は `docs/RELEASE.md` を参照。

## 使用する scripts

- `scripts/build_windows_installer.ps1`（配布用ビルド一括）
- `scripts/ensure_windows_engine.ps1`（PyInstaller エンジン生成）
- `scripts/publish_github_release.ps1`（GitHub Release 作成/更新）
- `scripts/pip.ps1`（venv 固定 pip 実行）
- `scripts/clean_caches.ps1`（キャッシュ削除）
- `scripts/generate_icon.py`（アイコン再生成）
- `scripts/check_audio.py`（マイク入力確認）
