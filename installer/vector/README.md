# Vector.co.jp 掲載用パッケージ

ベクターへのファイル登録では、**インストーラと利用者向けドキュメントを同じアーカイブ（ZIP）に同梱**する必要があります。

## 同梱ファイル

| ファイル | 内容 |
| --- | --- |
| `README.txt` | 利用者向け説明書（テキスト） |
| `README.html` | 利用者向け説明書（HTML・オフライン閲覧可） |
| `Voxera-Setup-<version>.exe` | インストーラ |

バージョン更新時は `README.txt` / `README.html` の版番号も合わせて更新してください。

## ZIP の作成

```powershell
.\scripts\build_windows_installer.ps1   # 未ビルドの場合
.\scripts\build_vector_package.ps1
```

出力: `installer/output/Voxera-Vector-<version>.zip`

## Vector への再申請

1. 管理画面で **差し替え登録申請**
2. **WEBアップ** で `Voxera-Vector-1.0.0.zip` をアップロード（200MB 以内）
3. **公開ファイル名** を `Voxera-Vector-1.0.0.zip` に変更（exe のみの場合は zip 名に合わせる）
4. 連絡事項に「README.txt / README.html を同梱しました」と一言あるとよい

掲載基準: https://www.vector.co.jp/for_authors/upload/standard.html

## エンドユーザー向け

Inno Setup により、インストール後は `{app}\docs\README.txt` と `README.html` にも同じ内容が配置されます。
