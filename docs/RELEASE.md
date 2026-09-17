# Voxera リリース手順

Windows は Inno セットアップ EXE を GitHub Releases に公開する運用に統一する。

> アプリ内サイレント自動更新フローの設計・実装・落とし穴は別ドキュメント [`docs/UPDATER.md`](UPDATER.md) を参照。

## 0. リリース前チェック

- [ ] **動作中の Voxera をすべて終了** — 開発機で `Voxera.exe` が走っていると、electron-builder が `desktop-electron\release\win-unpacked\resources\voxera-engine\_internal\scipy\...` 内のファイルをロックされて削除できず、ビルドが `ERR_ELECTRON_BUILDER_CANNOT_EXECUTE` で失敗する。タスクトレイのアイコンからも忘れず終了する。
- [ ] **YubiKey 5C NFC FIPS を挿入**（リリースビルド必須。署名なしビルドは不可）
- [ ] **`scripts/` 配下の PowerShell スクリプトが BOM 付き UTF-8** で保存されている — 日本語コメントを含むため、BOM なしだと `powershell -File` 起動時に cp932 として読まれて構文エラー（`'(' トークンが使用できません`）になる
- [ ] `desktop-electron/release/` を消す必要があるか確認（前回失敗ビルドの残骸がある場合）

## 1. バージョンを揃える

次を同じ値（例: `1.0.0`）に揃える。

1. `core/updater.py` の `APP_VERSION`
2. `desktop-electron/package.json` の `version`
3. ルート `package.json` の `version`（必要に応じて）
4. `installer/Voxera.iss` の `#define MyAppVersion`

`build_windows_installer.ps1` は 1〜4 の整合性チェックを内蔵しているので、ずれていると失敗する。`-SkipVersionCheck` でスキップ可。

## 2. Windows ビルド

```powershell
.\scripts\build_windows_installer.ps1
```

成果物:

- `installer/output/Voxera-Setup-<version>.exe`
- `desktop-electron/release/win-unpacked/Voxera.exe`

ビルド中に **2 回**、YubiKey の PIV PIN 入力が求められる:

1. **shell+engine**: `desktop-electron\release\win-unpacked\Voxera.exe`（Electron 本体、rcedit 後）+ 同梱の `resources\voxera-engine\Voxera.exe`（PyInstaller 出力）を 1 回の signtool 呼び出しでまとめて署名
2. **installer**: `installer\output\Voxera-Setup-<version>.exe`（Inno Setup 出力）

> 注: エンジン EXE を electron-builder 前に署名すると、electron-builder が `winCodeSign-2.6.0.7z` を展開しようとして symlink 権限エラー（Windows Developer Mode 必須）になるため、署名は必ず electron-builder 後に実施する。

### Python エンジンは毎回再ビルドされる（重要）

`build_windows_installer.ps1` は `scripts/ensure_windows_engine.ps1` を **`-Force` 付き** で呼び、PyInstaller を毎回フル実行する。ビルドログに以下が出ているはず：

```
PyInstaller → target\release\voxera-engine\ ...
... INFO: PyInstaller: ...
... INFO: Build complete!
```

逆に `Engine already present: ...` が出ていたら **再ビルドされていない**＝旧バージョンの `core/updater.py` の `APP_VERSION` が固定されたまま出荷される（v2.0.4 〜 v2.0.7 で実際に発生した事故）。詳細は [`docs/UPDATER.md` §2.4](UPDATER.md#24-pyinstaller-がキャッシュされapp_version-が古いまま固まる) 参照。

> 補足: `ensure_windows_engine.ps1 -Force` の呼び出しは **ハッシュテーブル splat** で行う必要がある。配列 splat (`@("-Force")`) は環境によって `[switch]` パラメータが位置引数扱いになり、`$Force=$false` のまま素通りすることがある。

**署名なしビルドは行わない。** `build_windows_installer.ps1` に `-SkipSign` は存在せず、完了時に shell / engine / installer の Authenticode を検証する。YubiKey 未挿入・PIN 誤り・signtool 失敗時はビルド全体がエラーで止まる。

エンジンの再ビルドを省きたい場合（バージョンを上げていない開発ビルドなど）は、`build_windows_installer.ps1` を編集して `ensureArgs.Force = $false` にするか、`ensure_windows_engine.ps1` を直接呼ばずに古い `target/release/voxera-engine/` を流用する。リリース時はこのショートカットを取らない。

## 2.1 コード署名のセットアップ（初回のみ）

### 前提

- YubiKey 5C NFC FIPS の PIV スロット 9a に SSL.com コード署名証明書が書き込み済み
- Windows 10/11 SDK インストール済み（`signtool.exe` が必要）
- 中間 CA を `certs\SSL_COM_CODE_SIGNING_INTERMEDIATE_CA_*.crt` として配置済み（`certs/README.md` 参照）

### 環境変数の設定

証明書のサムプリント（拇印）を環境変数で指定する。YubiKey 挿入時に取得:

```powershell
Get-ChildItem Cert:\CurrentUser\My | Where-Object { $_.Subject -like "*Shinji Takanashi*" } | Select-Object Thumbprint, Subject, NotAfter
```

ユーザー環境変数に永続化:

```powershell
[Environment]::SetEnvironmentVariable("VOXERA_SIGNING_THUMBPRINT", "<取得した40桁の16進文字列>", "User")
```

新しい PowerShell を起動すれば反映される。

### 署名動作確認（手動テスト）

任意の EXE で動作確認:

```powershell
copy target\release\voxera-engine\Voxera.exe test.exe
.\scripts\sign_windows.ps1 test.exe
.\scripts\sign_windows.ps1 -VerifyOnly test.exe
```

### トラブルシューティング

- `SignTool Error: No certificates were found that met all the given criteria`
  → YubiKey が抜けている、または `VOXERA_SIGNING_THUMBPRINT` が誤り。`Get-ChildItem Cert:\CurrentUser\My` で確認。
- `Error: SignerSign() failed. (-2146885623/0x80092009)` 系
  → タイムスタンプサーバーへの接続失敗。プロキシ環境か、`http://ts.ssl.com` が一時的に落ちている可能性。`-TimestampUrl http://timestamp.sectigo.com` を試す。
- PIN 入力ダイアログが出ない / 認識されない
  → YubiKey Smart Card Minidriver が古い可能性。YubiKey Manager 最新版を入れ直す。
- ECC P-384 鍵を使う場合
  → `scripts\sign_windows.ps1 -HashAlg SHA384` で実行。Voxera 既定（SSL.com IV Code Signing は通常 ECC P-256）は SHA256。
- `electron-builder` が `ERR_ELECTRON_BUILDER_CANNOT_EXECUTE` で失敗する（`cannot access ... it is being used by another process`）
  → 動作中の Voxera が `win-unpacked` のファイルをロックしている。タスクトレイのアイコンを含め全て終了してから再実行。それでも残骸が残る場合は `Remove-Item -Recurse -Force desktop-electron\release` してから再ビルド。
- PowerShell が「`または ステートメントのトークン ')' が使用できません`」のような構文エラーで即落ちする
  → 日本語コメントを含む PowerShell スクリプトが **BOM なし UTF-8** で保存され、`powershell -File` が cp932 として読んでいる。ファイルを BOM 付き UTF-8 に保存し直す（`scripts/` 配下は全て BOM 付きで揃えている）。

## 3. リリースノート / Changelog の更新

リリース前に **3 つのドキュメント** を同時に更新する。役割が異なるので使い分けに注意：

| ファイル | 役割 | 範囲 | 言語 |
|---|---|---|---|
| `release-notes/v<version>.md` | **GitHub Releases の本文に投入**。利用者向け文面。 | そのバージョンの差分のみ | 英語 |
| `CHANGELOG.md` | 累積の変更履歴（開発者参照用）。新エントリを **先頭に追加**。 | 全バージョン | 英語 |
| `docs/RELEASE_NOTES_ja.md` | 社内・翻訳メモ用。新エントリを **先頭に追加**。 | 全バージョン | 日本語 |

> `release-notes/` は「そのバージョンの差分だけ」（**v1.2.1 以降**の規則）、`CHANGELOG.md` と `RELEASE_NOTES_ja.md` は累積。3 つの内容が齟齬しないように同時更新する。

`repo_url` 等のリンクは `https://github.com/owaso30/Voxera-releases/releases/tag/v<version>` を使う。

## 4. GitHub Release 反映

```powershell
# タグが既にある場合（アセット差し替え等）
gh release edit v<version> --repo owaso30/Voxera-releases --notes-file "release-notes/v<version>.md"

gh release upload v<version> --repo owaso30/Voxera-releases `
  "installer/output/Voxera-Setup-<version>.exe#Voxera-Setup-<version>.exe" `
  "desktop-electron/release/win-unpacked/Voxera.exe#Voxera.exe" `
  --clobber
```

タグが無い新規バージョンの場合は `gh release create` で一発生成：

```powershell
gh release create v<version> --repo owaso30/Voxera-releases `
  --title "v<version>" `
  --notes-file release-notes/v<version>.md `
  "installer/output/Voxera-Setup-<version>.exe#Voxera-Setup-<version>.exe" `
  "desktop-electron/release/win-unpacked/Voxera.exe#Voxera.exe"
```

> **重要**: リリースは本体リポジトリ（`owaso30/Voxera`）ではなく **`owaso30/Voxera-releases`** にホストするため、`--repo` フラグを常に明示する。

## 5. 更新チェックとアプリ内サイレント更新

`core/updater.py` が GitHub Releases を参照し、has_update なら Setup EXE の URL を返す。Windows ではアプリ内アップデーターがその EXE をダウンロード→署名検証→サイレントインストール→自動再起動まで一気に通す。

設計・実装・過去にハマった罠の集約は [`docs/UPDATER.md`](UPDATER.md) を参照。新しい更新フローに手を入れる前に必ず目を通すこと（特に §2.1 の `'data'` リスナーの flowing-mode 罠と §2.4 のエンジンキャッシュ問題は再発しやすい）。

## 6. 関連ファイル

- `scripts/build_windows_installer.ps1`
- `scripts/sign_windows.ps1`（コード署名ラッパー）
- `scripts/ensure_windows_engine.ps1`（PyInstaller 呼び出し / `-Force` 必須）
- `installer/Voxera.iss`
- `desktop-electron/electron-builder.yml`
- `desktop-electron/src/main.ts`（ネイティブダイアログ + ダウンロード + 検証 + インストーラ起動）
- `core/updater.py`
- `certs/`（中間 CA）
- `release-notes/v<version>.md`（公開用・英語・差分のみ）
- `CHANGELOG.md`（開発者用・英語・累積）
- `docs/RELEASE_NOTES_ja.md`（社内・日本語・累積）
- `docs/UPDATER.md`（アプリ内アップデーターの設計・実装・罠）

