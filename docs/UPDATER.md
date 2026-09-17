# アプリ内サイレント更新（Windows）

v2.0.3 以降の Voxera（Windows）に組み込んでいる「アプリ内サイレント自動アップデーター」の **設計・実装・つまずいた落とし穴** をまとめる。v2.0.3 ～ v2.0.8 までの試行錯誤で得た知見の集約版。

公開リリース手順（バージョン揃え・コード署名・GitHub Releases 反映）は [`docs/RELEASE.md`](RELEASE.md) を参照。

---

## 1. 全体フロー

```
[v2.0.x の Voxera]
   ↓ Settings → Updates → Check for updates
core/updater.py (engine プロセス)
   ↓ GitHub Releases /latest を取得し、tag と APP_VERSION を比較
   ↓ has_update=true なら primary_url (Voxera-Setup-X.Y.Z.exe) を返す
desktop-electron/src/shell_main.ts (renderer)
   ↓ invoke("update_confirm_dialog") → main プロセスでネイティブ確認ダイアログ
   ↓ ユーザーが [Install and restart] を選択
   ↓ invoke("update_install", { url, version })
desktop-electron/src/main.ts:installUpdateWindows()
   1. URL のホスト名 / 拡張子を検証（github.com / *.githubusercontent.com / *.exe のみ）
   2. fetch + Transform ストリーム + pipeline で %TEMP% に保存（進捗を IPC イベントで通知）
   3. 保存ファイルのサイズが Content-Length と一致するか確認
   4. PowerShell の `Get-AuthenticodeSignature` で署名検証（Status='Valid' のみ通す）
   5. Inno Setup インストーラを /VERYSILENT で spawn（detached + unref）
   6. 600ms 待機 → app.quit()
[Inno Setup installer]
   7. 既存ファイルを上書きインストール（ウィザード窓も進捗ダイアログも非表示）
   8. [Run] の `skipifnotsilent` エントリで新しい Voxera.exe を runasoriginaluser で起動
[新バージョンの Voxera]
   9. 起動完了 → Check for updates は "You are up to date"
```

主要ファイル：

| 役割 | ファイル |
|---|---|
| 更新検知（GitHub API） | `core/updater.py` |
| エンジン側 IPC ハンドラ | `engine_main.py` の `check_update` |
| ネイティブダイアログ + ダウンロード + 検証 + 起動 | `desktop-electron/src/main.ts`（`confirmUpdateDialog` / `installUpdateWindows`） |
| 更新 UI（ボタン内プログレスバー） | `src/shell_main.ts` の `renderSettingsUpdates` + `src/style.css` の `.btn--progress` |
| UI 文言 | `src/strings.ts` の `settingsUpdate*` |
| インストーラ設定 | `installer/Voxera.iss` の `[Setup]` / `[Run]` |

---

## 2. 落とし穴と教訓

### 2.1 進捗計測は `'data'` リスナーで取らない（HashMismatch の真因）

**症状**: ダウンロード完了後の `Get-AuthenticodeSignature` が `Status: HashMismatch` を返す。`gh` で同じ URL を手元で取得して `Get-AuthenticodeSignature` を実行すると `Valid`。GitHub 上のファイルは壊れていない。

**原因**: 初期実装は次のように Node Readable に `'data'` リスナーを付けて進捗を取り、その後 `pipeline()` で書き込んでいた:

```ts
const nodeStream = Readable.fromWeb(res.body as never);
nodeStream.on("data", (chunk) => { written += chunk.length; ... });
await pipeline(nodeStream, fileStream); // ← ここに来る前に flowing mode に切替
```

`'data'` リスナーを付けた瞬間に Readable は flowing mode に遷移し、まだ `pipeline()` が pipe を接続していない時点で先頭のチャンクが流れ始める。最初のチャンクは `'data'` リスナーには届く（だから `written` には加算される）が、`fileStream` には書かれないまま消える。結果として **Content-Length と一致するサイズのファイルが保存される（最後の数チャンクが多めに残る）** が、内容は先頭が欠落した状態になり、Authenticode の埋め込みハッシュとずれて HashMismatch になる。

**正解**: 進捗は in-line `Transform` で取る。`pipeline(reader, meter, writer)` の 1 本のパイプで完結させれば順序とロスは保証される。

```ts
const meter = new Transform({
  transform(chunk, _enc, cb) {
    written += chunk.length;
    onProgress(written, total);
    cb(null, chunk);
  },
});
await pipeline(nodeStream, meter, fileStream);
```

**追加の防御**: 保存後に `fsp.stat(dest).size === Content-Length` を確認して、不整合なら早期に弾く。

該当 PR: v2.0.5。実装は `downloadFileWithProgress` を参照。

---

### 2.2 `/SILENT` は完全に静かではない

**症状**: `installerArgs = ["/SILENT", ...]` で起動しても、インストール中に小さな進捗ダイアログが一瞬チラ見えする。

**原因**: Inno Setup の仕様で `/SILENT` は「ウィザードページ（Welcome / Select Destination / Finished）を出さない」だけで、**進捗ダイアログ自体は出る**。完全に裏で動かすなら `/VERYSILENT` が必要。

**正解**:

```ts
const installerArgs = [
  "/VERYSILENT",
  "/SUPPRESSMSGBOXES",
  "/CLOSEAPPLICATIONS",
  "/RESTARTAPPLICATIONS",
  "/NORESTART",
];
```

該当 PR: v2.0.7。

---

### 2.3 `RestartApplications=yes` は `app.quit()` した親には効かない

**症状**: インストールは進むのに、終了後に Voxera が自動で立ち上がらない。

**原因**: Inno Setup の `RestartApplications=yes` は **Setup 自身が Restart Manager 経由で閉じたアプリ** だけを終了後に再起動する。一方、Voxera 側は spawn 直後に `app.quit()` して死ぬので、Setup が起動した時点ではすでに Voxera プロセスが消えており、Restart Manager に登録されない → 再起動対象なし。

**正解**: 自動再起動は **インストーラの `[Run]` セクション** で確実に行う。

```ini
[Run]
; 手動インストール時: Finished ページの「Launch Voxera」チェックボックス（デフォルト ON）
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
; サイレント更新時: 完了直後に自動起動
; runasoriginaluser を付けないと、管理者昇格 Setup から管理者権限の Voxera が起動して挙動が変わる
Filename: "{app}\{#MyAppExeName}"; Flags: nowait skipifnotsilent runasoriginaluser
```

`CloseApplications=yes` / `RestartApplications=yes` は **万一 `app.quit()` がインストーラより遅れて完了した場合の保険** として残してある。実質的な自動再起動は上記 `[Run]` の 2 行目が担う。

該当 PR: v2.0.7。

---

### 2.4 PyInstaller がキャッシュされ、`APP_VERSION` が古いまま固まる

**症状**: 新バージョンに更新してもアプリ内で `Check for updates` が「v2.0.x is available」と言い続ける。再起動後すぐにまた "available"。

**原因**: `scripts/ensure_windows_engine.ps1` は **既存の `target/release/voxera-engine/Voxera.exe` があれば PyInstaller を呼ばない** キャッシュ判定を持っており、`-Force` を渡さない限りスキップする。さらに、`scripts/build_windows_installer.ps1` から **配列 splat (`@ea`)** で `-Force` を渡していたため、PowerShell の `[switch]` パラメータが正しくバインドされず、`$Force` がずっと `$false` のままだった。結果として **v2.0.4 以降、毎回のリリースで v2.0.4 ビルド時の Python エンジン** がそのまま使い回されていた。`core/updater.py` の `APP_VERSION` も `'2.0.4'` で凍結。GitHub の最新タグはどれも「新しい」と判定されていた。

**正解 1**: `build_windows_installer.ps1` から `ensure_windows_engine.ps1` を呼ぶときは **ハッシュテーブル splat** を使う。

```powershell
# ✗ 配列 splat: -Force が位置引数扱いされて $Force=$false のままになることがある
$ea = @("-Force")
& $ensure @ea

# ✓ ハッシュテーブル splat: 名前付きで確実に [switch] にバインド
$ensureArgs = @{ Force = $true }
if ($NoClean) { $ensureArgs.NoClean = $true }
& $ensure @ensureArgs
```

**正解 2**: リリースビルドではエンジン再ビルドは必須。`-Force` を常に渡す（現在の `build_windows_installer.ps1` は既にこうなっている）。

**検証方法**: ビルドログに以下が出れば再ビルドされている。

```
PyInstaller → target\release\voxera-engine\ ...
... INFO: PyInstaller: ...
... INFO: Build complete!
```

逆に `Engine already present: ...` が出ている場合はキャッシュヒットで再ビルドされていない。

該当 PR: v2.0.8。

---

### 2.5 ネイティブダイアログは Markdown を描画しない

**症状**: GitHub Release の本文をそのまま `dialog.showMessageBox` の `detail` に渡すと、`#` や `**bold**` が記号のまま並んで見栄えが悪い。

**原因**: Electron の `dialog.showMessageBox` は **プレーンテキスト** しか扱えない。

**正解**: 本文を渡す前に簡易な Markdown ストリップを通す（`stripMarkdownForDialog`）。完全な MD パーサは不要で、`#` 見出し、`**bold**` / `__bold__`、`*em*` / `_em_`、`` `code` ``、リンク `[text](url)`、画像 `![alt](url)`、水平線、引用 `>`、リストマーカー `- / * / + → •`、フェンスドコードブロックの 8 種をベタに削除/置換すれば実用上十分。

該当 PR: v2.0.5。実装は `desktop-electron/src/main.ts` の `stripMarkdownForDialog`。

---

### 2.6 進捗 UI は補助行とボタンを二重で出さない

**症状（旧 UI）**: ボタンに「Downloading… % ( / MB)」のテンプレ穴空き文字列、その下に「Downloading… 35% (48.4 / 139.0 MB)」が別行で表示。情報が二重で見栄えが悪い。

**正解**: ボタン自体を進捗バー化する。

- CSS 変数 `--progress: 35%` を JS から動的に与える
- `::before` で `position: absolute; inset: 0; width: var(--progress)` を緑系グラデーションで塗る
- ボタン内のテキストは完全な単一ラベル `Downloading… 35% (48.4 / 139.0 MB)` を入れる
- 検証 / 起動など総量不明フェーズは `.is-indeterminate` クラスでシマー アニメーション
- エラー時は `.is-error` で赤系背景に切り替え、ラベルを保持

該当 PR: v2.0.5。実装は `src/style.css` の `.btn--progress` ブロックと `src/shell_main.ts` の `renderSettingsUpdates`。

---

### 2.7 Inno Setup の `CloseApplicationsFilter` を忘れない

ファイル名で実行中プロセスを特定するため、Inno Setup の `[Setup]` に以下を入れる。

```ini
CloseApplications=yes
CloseApplicationsFilter=Voxera.exe
RestartApplications=yes
```

これがないと、万一 `app.quit()` がインストーラの起動より遅れた場合に「Voxera.exe が使用中で上書きできない」エラーで失敗する。`/CLOSEAPPLICATIONS` 引数だけでは実行中プロセスを Setup 側がどう探すかが曖昧で、フィルタ名前付けで明示するのが確実。

---

## 3. テスト戦略

サイレント更新フローは **アプリ自身がアプリを置き換える** ので、開発中（`npm run dev` や `electron --inspect`）では再現できない。検証には実際にインストールされたバイナリ同士のチェーンが必要：

1. **古い側を本物のインストーラで導入**。例: 修正前の v2.0.7 を `installer/output/Voxera-Setup-2.0.7.exe` で手動インストール。
2. **新しい側を GitHub Releases に公開**。例: v2.0.8 を `gh release create`。
3. 古い側で **Settings → Updates → Check for updates**。
4. 期待動作:
   - ネイティブダイアログ（Markdown ストリップ済み）
   - ボタン内プログレスバーが左→右
   - Verifying signature… / Launching installer… のシマー
   - **ウィザード窓も進捗ダイアログも一切出ない**
   - 数秒後に新バージョンが自動起動
   - 再度 Check for updates → "You are up to date (vX.Y.Z)"

更新フロー自体に修正を入れる場合、**修正は次のバージョンからしか効かない** ことに注意：

- v2.0.3 / v2.0.4 のダウンロード処理にバグ → 修正は v2.0.5 に入るが、v2.0.3 → v2.0.5 の自動更新では旧バグ持ちのダウンロード処理が走る → 失敗する
- v2.0.5 を **手動インストール** して初めて修正されたダウンロード処理が動く
- v2.0.5 → v2.0.6（同じ修正済みコード）で自動更新が初めて E2E で通る

なので「直したい挙動」と「直したことを確認できるバージョン」の間に最低 1 つ ダミーバージョンが必要になる場合がある。

---

## 4. セキュリティ境界

- **配信元の制限**: `installUpdateWindows` で URL の `hostname` を `github.com` / `*.github.com` / `*.githubusercontent.com` のいずれかに制限。任意 URL からの EXE 取得を禁じる。
- **拡張子の制限**: `*.exe` のみ。
- **Authenticode 検証**: ダウンロード後、サイレント実行の前に必ず `Get-AuthenticodeSignature` で `Status='Valid'` を確認。失敗時はインストーラを `unlink` して打ち切り。
- **サイズ検証**: Content-Length と一致しない場合は破棄。
- **権限**: `runasoriginaluser` で再起動。管理者昇格で動くインストーラから元のユーザー権限に降りる。

---

## 5. 既知の制限

- 開発環境（非パッケージ実行）ではサイレント更新フローは使えず、`shell_main.ts` のフォールバックでブラウザにリリースページを開くのみ。
- IV 証明書のため SmartScreen のレピュテーション蓄積が必要。初回ダウンロードでは警告が出る可能性あり（v2.0.2 で署名導入。蓄積量が一定に達すれば消える）。
