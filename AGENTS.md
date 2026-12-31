# Voxera

- `rg --files` / `rg -n` で絞り、必要な行だけ読む。生成物・依存物・実行時データの一括読取と、回答でのコード全文再掲は避ける。
- 録音・転写・注入は `engine_main.py` → `core/engine_pipeline.py`。ライブは `core/live_interval_inject.py`、Windows IME は `core/os_ime_input.py`。
- UI は `src/`、Electron IPC は `desktop-electron/src/`。文言は `src/strings.ts` と `core/i18n.py`（`tr`）。
- 設定は `core/settings.py` の `settings_manager` 経由。`data/` は実行時データ。既存スキーマを保つ。Python のログは `logging.getLogger(__name__)`。
- Python 依存は `scripts/pip.ps1` でリポジトリの venv に入れる。変更箇所の検証は `.\venv\Scripts\python.exe -m pytest tests/test_対象.py`（対象に置換）、UI／Electron は `npm run build`。
- Windows 配布ビルドは署名必須。該当作業時に `docs/BUILD.md`、`docs/RELEASE.md`、更新機能なら `docs/UPDATER.md` を読む。その他の構成は `README.md`。
