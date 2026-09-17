# certs/

Windows コード署名で `signtool /ac` に渡す中間 CA を配置するディレクトリ。

## 同梱ファイル

| ファイル | 役割 | Git 追跡 |
|---|---|---|
| `SSL_COM_CODE_SIGNING_INTERMEDIATE_CA_ECC_R2.crt` | SSL.com Code Signing 中間 CA（ECC） | ✅（公開情報） |

リーフ証明書（`shinji takanashi.crt` 等）は YubiKey 9a スロットに格納済みのため、本ディレクトリには配置しない。
ルート CA（`SSL_COM_ROOT_CERTIFICATION_AUTHORITY_ECC.crt`）は Windows ルートストアで信頼されるため通常不要。

## 取得方法

1. SSL.com アカウント → 該当オーダー → `Download certificate bundle` → `Individual certificates`
2. ZIP を展開し、ファイル名に `INTERMEDIATE` が含まれる `.crt` をこのディレクトリへコピー

## 利用箇所

- `scripts/sign_windows.ps1` が `/ac` パラメータに渡し、署名チェーンに同梱する。
