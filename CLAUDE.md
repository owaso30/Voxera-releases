# Voxera — AI 協働用ガイド

Claude がこのプロジェクトを効率的に扱うための参照ドキュメント。トークンを無駄にしないよう、必要最小限の情報のみ記載する。

## TL;DR（即参照）

- **何か探す** → §3 ファイルマップで候補を特定 → `Read` で該当箇所のみ
- **意味で探す** → `SemanticSearch`。名前・文字列は `Grep`
- **避ける** → 不要なファイル全文読取、コード全文の再掲、広域な `SemanticSearch`

---

## 1. プロジェクト概要

**Voxera** は音声入力アプリ。ホットキーで録音 → Groq/Whisper で転写 → LLM で校正 → テキスト注入（またはコマンド実行）。

- **シェル**: Electron — トレイ、メインウィンドウ（設定・辞書・履歴）、フローティングバー用第 2 ウィンドウ
- **エンジン**: Python 3.x（`engine_main.py`）— 子プロセス。JSON Lines IPC（stdin/stdout）でシェルと連携
- **主な依存（Python）**: groq, sounddevice, pyperclip, openai, keyboard (Windows)
- **API**: プロキシ経由 (`voxera-api.owaso.workers.dev`) — Free はアプリトークン、ログインユーザーはセッションで認証

---

## 2. アーキテクチャ（処理フロー）

```
desktop-electron (main + preload)
  ├─ トレイ / 設定・辞書・履歴 UI (src/shell_main.ts)
  ├─ フローティングバー (src/float_main.ts)
  └─ 子プロセス: engine_main.py (VOXERA_APP_ROOT を渡す)

engine_main.py
  └─ HotkeyManager → toggle_recording()
       └─ AudioRecorder → Transcriber (Groq API)
       └─ proofreader → dictionary_manager.apply()
       └─ custom_instructions_manager.apply_instructions()
       └─ process_router() → execute_actions() / replace_selected_text()
```

- **選択テキストあり**: 音声 → 校正 → 辞書 → カスタム指示 → 置換
- **選択テキストなし**: 同上 → ルーター → テキスト or キーコマンド注入

---

## 3. ファイルマップ（どこに何があるか）


| 責務               | ファイル                                                      | 備考                                                                              |
| ---------------- | --------------------------------------------------------- | ------------------------------------------------------------------------------- |
| Python エントリ      | `engine_main.py`                                          | ヘッドレスエンジン・IPC・録音パイプライン                                                          |
| IPC 補助           | `core/engine_ipc.py`                                      | stdout イベント / stdin コマンド                                                        |
| 録音               | `core/audio.py`                                           | AudioRecorder, VAD                                                              |
| 転写               | `core/transcriber.py`                                     | Groq Whisper, pipeline (転写→校正)                                                  |
| 校正               | `core/proofreader.py`                                     | Groq LLM                                                                        |
| ルーティング           | `core/router.py`                                          | 音声キーワード → キー操作                                                                  |
| 注入               | `core/injector.py`                                        | 選択取得(UIA/AX), 置換, キー送信                                                          |
| プラットフォーム         | `core/platform.py`                                        | HotkeyManager, send_key（Windows）                                               |
| API設定            | `core/api_config.py`                                      | get_groq_config, get_llm_config, プロキシURL, `POLAR_CHECKOUT_URL`, Store 製品ページ URL |
| 設定               | `core/settings.py`                                        | settings_manager, data/settings.json                                            |
| プラン/使用量          | `core/license.py`                                         | plan/機能制限, 月次文字数カウント（data/usage.json）                                           |
| アカウント            | `core/account.py`                                         | account_manager（session/user/plan/subscription）                                 |
| 同期               | `core/sync.py`                                            | sync_manager（settings/dictionary/history）                                       |
| i18n             | `core/i18n.py`                                            | tr(key)（Python 側。Web UI は `src/strings.ts`）                                     |
| 辞書               | `core/dictionary.py`                                      | dictionary_manager, data/dictionary.json                                        |
| カスタム指示           | `core/custom_instructions.py`                             | data/custom_instructions.json                                                   |
| 履歴               | `core/history.py`                                         | HistoryManager, data/history.json                                               |
| 画面コンテキスト         | `core/screen_context.py`                                  | Whisper 用プロンプト単語                                                                |
| Electron シェル  | `desktop-electron/src/`                                    | `main.ts`, `preload.ts`, `engine_ipc.ts`；設定は `electron-builder.yml`          |
| Web UI           | `src/shell_main.ts`, `src/float_main.ts`, `src/style.css` | Vite + TypeScript                                                               |
| LLM クライアント       | `core/llm_client.py`                                      | 校正・カスタム指示用 OpenAI互換                                                             |
| リトライ             | `core/retry.py`                                           | retry_api_call, call_with_retry                                                 |
| アップデート（検知）        | `core/updater.py`                                         | GitHub `releases/latest` 比較。`APP_VERSION` 変更時はビルドで PyInstaller `-Force` 必須 |
| アップデート（実行）        | `desktop-electron/src/main.ts` `installUpdateWindows`     | DL→Authenticode 検証→`/VERYSILENT` 起動→`[Run] skipifnotsilent` で自動再起動。詳細 `docs/UPDATER.md` |
| Windows エンジン | `Voxera_engine_windows.spec`                              | PyInstaller onedir（`build_windows_installer.ps1` は `--distpath target/release`）→ `target/release/voxera-engine/` |
| ビルド一括            | `scripts/build_windows_installer.ps1`                     | `ensure_windows_engine.ps1` → `desktop-electron`（electron-builder `--win dir`）→ Inno |
| pip（venv 固定）     | `scripts/pip.ps1`（Windows）                                 | グローバル `pip` を使わず `venv` 内のみ実行（他 OS は `venv/bin/pip` 等を直接）               |
| マイク確認（任意）   | `scripts/check_audio.py`                                  | 既定入力デバイスの RMS のみ表示（本番フローとは無関係）                                       |
| エディタ             | `.vscode/settings.json`                                   | 既定 Python を `venv/Scripts/python.exe`                                           |
| Worker / D1      | `server/`                                                 | `wrangler.toml`, `src/index.js`, …                                              |
| ランディング           | `landing/`                                                | 製品 LP。[LANDING_CLOUDFLARE.md](docs/LANDING_CLOUDFLARE.md)                       |
| ドキュメント           | `docs/*.md`                                               | BUILD, RELEASE, **UPDATER**（アプリ内自動更新の設計・罠）等                            |


**テスト**: `tests/test_*.py` — `pytest`

---

## 4. トークン節約のための行動指針

### 4.1 コード検索の優先順位

1. **特定処理の場所が分かっている** → `Read` で該当ファイルの該当範囲のみ読む
2. **「どのファイルにあるか」が不明** → 上記ファイルマップを参照し、候補を特定してから読む
3. **意味で探す** → `SemanticSearch` を使う（`Grep` は名前・文字列の完全一致向け）

### 4.2 読み方のルール

- ファイル全体を読む前に、目的の処理（関数名・クラス名）が含まれる行を `Grep` で絞る
- 変更対象が明確な場合は `offset` / `limit` で必要な部分だけ読む
- 録音〜注入の流れは `engine_main.py` と `core/transcriber.py` / `core/injector.py` を優先

### 4.3 説明・回答のルール

- 質問への回答は要点に絞り、不要なコード全文の再掲は避ける
- 変更理由と差分が分かる簡潔な説明を心がける
- 長文の説明が必要なときは見出しや箇条書きで構造化する

---

## 5. 主要な規約・パターン

- **ロガー**: `logger = logging.getLogger(__name__)` でモジュール別
- **設定**: `settings_manager.get('key', default)` — キーは `settings.json` に依存（Web からは `invoke` 経由のデータ API）
- **UI 文言（Python）**: `tr('key')` — `core/i18n.py` の `_UI_STRINGS`
- **注入**: Windows UIA (COM)、フォールバックでクリップボード
- **テスト**: `pytest` — `tests/test_*.py`

---

## 6. よくある編集パターン


| 編集内容             | 主なファイル                                                    |
| ---------------- | --------------------------------------------------------- |
| 新UI文言（Web）       | `src/strings.ts`                                          |
| 新UI文言（Python/通知） | `core/i18n.py`                                            |
| 転写・校正ロジック        | `core/transcriber.py`, `core/proofreader.py`              |
| コマンドキーワード        | `core/router.py`, `data/settings.json` (special_commands) |
| 注入・選択取得          | `core/injector.py`                                        |
| ホットキー・プラットフォーム   | `core/platform.py`                                        |
| 設定項目追加           | `core/settings.py`, `src/shell_main.ts`                   |
| API・プロキシ         | `core/api_config.py`                                      |
| シェル IPC / トレイ    | `desktop-electron/src/main.ts`, `preload.ts`, `engine_ipc.ts` |
| アプリ内自動更新         | `core/updater.py`（検知）, `desktop-electron/src/main.ts`（DL/検証/起動）, `installer/Voxera.iss`（`[Run]`）。設計と罠は `docs/UPDATER.md` |
| Windows ビルド/署名   | `scripts/build_windows_installer.ps1`, `scripts/sign_windows.ps1`。**署名なしビルド禁止**（`-SkipSign` なし）。罠は `docs/RELEASE.md` §0 と §2 |


---

## 7. 注意事項

- **data/** 内の JSON は実行時に読み書きされる。スキーマは各マネージャー（settings, dictionary, history）の実装に合わせる
- **server/** は Cloudflare Workers のプロキシ。必要時のみ参照
- **プラン**: `core/license.py` が Free/Pro の機能制限と月次使用量を制御（plan_type は account に従う）

