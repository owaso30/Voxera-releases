# 変更履歴

Voxera の変更点を記録します。公開リリースは [Voxera-releases](https://github.com/owaso30/Voxera-releases) で配布しています。

**公開リリース本文の言語: 日本語のみ**。利用者向けの文章を `release-notes/vX.Y.Z.md` に書き、`publish_github_release.ps1 -NotesFile` で掲載します。内部メモは [`docs/RELEASE_NOTES_ja.md`](docs/RELEASE_NOTES_ja.md)。

## [1.0.0](https://github.com/owaso30/Voxera-releases/releases/tag/v1.0.0) — 2026-06-21

### Voxera をリリース

Windows 向けデスクトップ音声入力アプリ **Voxera** の初回公開リリースです。

- **カーソル位置への音声入力** — ホットキーで録音 → 文字起こし → AI 校正 → 入力欄へ挿入。
- **多言語ハブ** — 日本語で話して、出力先の言語・文体に整えた文章を入力欄へ。
- **選択範囲の音声編集** — 選んだテキストに音声で指示して、その場で書き換え。
- **ライブ注入** — 長い録音中も一定間隔でカーソルへ逐次貼り付け。
- **カスタム辞書（最大 800 語）／カスタム指示／声でショートカット**。
- **サインイン** — Google・Microsoft。設定・辞書・履歴をクラウド同期。
- **料金** — 無料は月 1,500 ワード、Pro は無制限（月額 5 米ドル／年額 48 米ドル）。
