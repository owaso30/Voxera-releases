# Voxera

Windows 向けの音声入力デスクトップアプリです。ホットキーで録音し、Groq Whisper で転写、LLM で校正したテキストを、いまフォーカスのある入力欄へ注入します。

製品サイト: [voxera-voiceapp.com](https://voxera-voiceapp.com/)

## このリポジトリについて

このリポジトリは次の 2 つを兼ねています。

1. **配布** — Windows インストーラを [GitHub Releases](https://github.com/owaso30/Voxera-releases/releases) に置く場所（アプリ内自動更新の参照先でもあります）
2. **ソース公開** — 開発本体は非公開リポジトリです。ここはその **ポートフォリオ向けスナップショット** です

再配布・改変・商用利用はできません（[LICENSE](LICENSE)）。本番のアプリトークン、Cloudflare のリソース ID、OAuth クライアント ID など、運用に直結する値はプレースホルダに置き換えています。

## ダウンロード

最新の Windows インストーラは [Releases](https://github.com/owaso30/Voxera-releases/releases/latest) から入手できます。

## アーキテクチャ

```
desktop-electron (tray / settings UI / floating bar)
        │  JSON Lines IPC
        ▼
engine_main.py  →  録音 → Groq 転写 → LLM 校正 → 辞書 / カスタム指示
                        │
                        ├─ 選択テキストあり → 置換
                        └─ なし → ルーター → テキスト注入 or キー操作

Cloudflare Worker (voxera-api)
  認証・レート制限・利用量・Polar Webhook
  Groq / OpenAI キーは Worker Secrets のみ（クライアントに載せない）
```

選定の意図（目的とコスト）は [docs/TECH_STACK_RATIONALE.md](docs/TECH_STACK_RATIONALE.md) にまとめています。

## 技術スタック

| 層 | 技術 | 役割 |
|----|------|------|
| シェル | Electron + TypeScript + Vite | トレイ、設定 UI、フローティングバー、署名付き自動更新 |
| エンジン | Python 3 | 録音、転写、校正、辞書、UIA / クリップボード注入 |
| API | Cloudflare Workers + D1 + KV | プロキシ、アカウント、同期、月次利用量 |
| 課金 | Polar.sh | Checkout / Customer Portal / Webhook |
| 配布 | PyInstaller + Inno Setup + Authenticode | 署名必須の Windows インストーラ |

## ソースの見どころ

実装を追うときの入口です。

| 見たいこと | ファイル |
|------------|----------|
| 録音〜注入のパイプライン | [`engine_main.py`](engine_main.py) |
| 転写 → 校正 | [`core/transcriber.py`](core/transcriber.py), [`core/proofreader.py`](core/proofreader.py) |
| 選択取得・テキスト注入 | [`core/injector.py`](core/injector.py) |
| 音声キーワード → キー操作 | [`core/router.py`](core/router.py) |
| Electron メイン / 更新 | [`desktop-electron/src/main.ts`](desktop-electron/src/main.ts) |
| API プロキシ・課金 Webhook | [`server/src/index.js`](server/src/index.js) |
| スタック選定の根拠 | [`docs/TECH_STACK_RATIONALE.md`](docs/TECH_STACK_RATIONALE.md) |

## ディレクトリ

| パス | 役割 |
|------|------|
| `core/` | Python コア（転写・注入・設定・ライセンス等） |
| `src/` | Web UI（TypeScript / Vite） |
| `desktop-electron/` | Electron シェル |
| `engine_main.py` | エンジンエントリ（IPC・録音パイプライン） |
| `server/` | Cloudflare Worker |
| `landing/` | 製品ランディングページ |
| `docs/` | ビルド・リリース・運用・プライバシー |
| `tests/` | pytest |
| `installer/` | Inno Setup 定義（`vector/` は Vector.co.jp 掲載用の説明書） |
| `scripts/` | インストーラビルド・署名・Vector パッケージ作成 |

開発者向けのファイルマップは [`CLAUDE.md`](CLAUDE.md) にもあります。

## ドキュメント

| 文書 | 内容 |
|------|------|
| [TECH_STACK_RATIONALE.md](docs/TECH_STACK_RATIONALE.md) | 技術選定の目的とコスト |
| [BUILD.md](docs/BUILD.md) | ビルド手順 |
| [RELEASE.md](docs/RELEASE.md) | リリースとコード署名 |
| [UPDATER.md](docs/UPDATER.md) | アプリ内自動更新 |
| [PRODUCTION_SCALING.md](docs/PRODUCTION_SCALING.md) | レート制限・利用量・アラート |
| [CHANGELOG.md](CHANGELOG.md) | 変更履歴 |

ローカルで動かして本番 API を叩くことは想定していません。クローンは構成と実装の閲覧用です。
