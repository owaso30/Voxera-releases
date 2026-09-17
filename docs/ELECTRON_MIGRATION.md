# Electron シェル（運用メモ）

**移行状況:** リポジトリから Tauri 経路（`src-tauri` 等）を除去済み。以降の標準は **desktop-electron** です。

下記の §4〜6 は **過去の Canary 計画**の記録として残す。

## 1. 開発起動

```powershell
# 依存インストール（初回）
cd desktop-electron
npm install

# ルート UI + Electron shell を同時起動
npm run dev
```

ルートからは次でも可:

```powershell
npm run electron:dev
```

## 2. ビルド

```powershell
cd desktop-electron
npm run build
```

- ルート `src/` の Vite ビルドを再利用
- Electron main/preload は `desktop-electron/dist/` に出力

## 3. 配布パッケージ

### Windows (AppX + NSIS)

```powershell
npm run dist:win
```

## 4. Canary 運用基準（履歴）

~~Canary 期間は Tauri 版を残し、Electron 版を限定配布して比較する。~~

### 収集する指標

- 起動成功率（10秒以内に main UI 表示）
- トレイ操作成功率（Settings / Toggle が反応する率）
- エンジン接続成功率（起動時 `engine_stopped` にならない率）
- 24時間クラッシュ率

### 合格ライン（目安）

- 起動成功率 99.5%以上
- トレイ操作成功率 99.9%以上
- 24時間クラッシュ率 0.5%未満

## 5. 切替手順（履歴・完了）

Tauri 経路の削除は実施済み。新規作業者は **build_windows_installer** / **build:windows-installer** を参照。

## 6. ロールバック

重大障害時は、**前回リリースの MSIX/インストーラ**（Partner Center または社内配布物）に戻し、本リポジトリで原因修正後に再申請・再提出する。
