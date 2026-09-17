# GitHub Release 用ノート（1 タグ 1 ファイル）

## 公開本文のルール（ユーザー向け）

- **言語: 日本語のみ**（GitHub のリリース本文）。
- **各リリース:** そのバージョンで変わったことを、利用者目線で書く（技術選定・内部ファイル・認定番号・不具合の技術的な再現手順などは書かない）。

公開用の本文を `release-notes/vX.Y.Z.md` に書き、`publish_github_release.ps1 -NotesFile` で掲載する。

例（**v1.0.0**）: `.\scripts\publish_github_release.ps1 -Version 1.0.0 -NotesFile release-notes\v1.0.0.md`

`-Version` はリポジトリ内の版と一致させる（`core/updater.py`・`installer/Voxera.iss`・`desktop-electron/package.json`・`package.json`。全体リストは **[docs/RELEASE.md](../docs/RELEASE.md)** §1）。
