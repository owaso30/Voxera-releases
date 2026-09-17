# Voxera Windows コード署名ラッパー
#
# YubiKey 5C NFC FIPS（PIV スロット 9a）に格納された SSL.com Code Signing 証明書で
# 指定ファイルに Authenticode 署名を付与する。複数ファイルを 1 回の signtool 呼び出しに
# まとめることで PIV PIN プロンプト回数を最小化する。
#
# 必要環境変数（いずれか）:
#   $env:VOXERA_SIGNING_THUMBPRINT  推奨。証明書の SHA-1 サムプリント（空白なし、大小無視）
#   $env:VOXERA_SIGNING_SUBJECT     代替。Subject CN（例: "Shinji Takanashi"）
#
# 既定タイムスタンプサーバー: http://ts.ssl.com（SSL.com 推奨、RFC3161）
# 既定ハッシュ: SHA256（ECC P-256 と整合）

param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string[]]$Files,
    [string]$Thumbprint,
    [string]$Subject,
    [string]$IntermediateCa,
    [string]$TimestampUrl = "http://ts.ssl.com",
    [string]$Description,
    [string]$Url = "https://github.com/owaso30/Voxera-releases",
    [ValidateSet("SHA256", "SHA384")]
    [string]$HashAlg = "SHA256",
    [switch]$DualSign,
    [switch]$VerifyOnly
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

# signtool.exe を Windows Kits（10.x）配下から最新 SDK バージョンを選択。
# `bin\<version>\x64\signtool.exe` の固定レイアウトを直接列挙して再帰探索を避ける。
function Resolve-SignTool {
    foreach ($base in @("${env:ProgramFiles(x86)}\Windows Kits\10\bin", "${env:ProgramFiles}\Windows Kits\10\bin")) {
        if (-not (Test-Path $base)) { continue }
        $versions = Get-ChildItem -Path $base -Directory -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -match '^10\.' } |
            Sort-Object Name -Descending
        foreach ($v in $versions) {
            $candidate = Join-Path $v.FullName "x64\signtool.exe"
            if (Test-Path -LiteralPath $candidate) { return $candidate }
        }
        # バージョンフォルダ無しレイアウト（ごく古い SDK）にもフォールバック
        $direct = Join-Path $base "x64\signtool.exe"
        if (Test-Path -LiteralPath $direct) { return $direct }
    }
    # 最後の手段: PATH 上の signtool.exe
    $cmd = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    Write-Error "signtool.exe not found. Install Windows 10/11 SDK (Signing Tools for Desktop Apps)."
}

function Resolve-Certificate {
    param([string]$Thumb, [string]$Subj)
    $stores = @("Cert:\CurrentUser\My", "Cert:\LocalMachine\My")
    foreach ($store in $stores) {
        if (-not (Test-Path $store)) { continue }
        $items = Get-ChildItem -Path $store -ErrorAction SilentlyContinue
        if ($Thumb) {
            $hit = $items | Where-Object { $_.Thumbprint -ieq ($Thumb -replace '\s', '') }
            if ($hit) { return $hit | Select-Object -First 1 }
        } elseif ($Subj) {
            $hit = $items | Where-Object { $_.Subject -like "*CN=$Subj*" -or $_.Subject -like "*$Subj*" }
            if ($hit) { return $hit | Select-Object -First 1 }
        }
    }
    return $null
}

# パラメータ未指定時は環境変数から補う。両方未設定なら ksubject フォールバック
if (-not $Thumbprint) { $Thumbprint = $env:VOXERA_SIGNING_THUMBPRINT }
if (-not $Subject)    { $Subject    = $env:VOXERA_SIGNING_SUBJECT }
if (-not $IntermediateCa) {
    $defaultCa = Get-ChildItem -Path (Join-Path $root "certs") -Filter "SSL_COM_CODE_SIGNING_INTERMEDIATE_CA_*.crt" -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($defaultCa) { $IntermediateCa = $defaultCa.FullName }
}

# 既定 description は Voxera の製品名。/d は Windows の UAC ダイアログに表示される。
if (-not $Description) { $Description = "Voxera" }

# 入力ファイル正規化（相対 → 絶対）+ 存在チェック
$absFiles = @()
foreach ($f in $Files) {
    if (-not (Test-Path -LiteralPath $f)) { Write-Error "File not found: $f" }
    $absFiles += (Resolve-Path -LiteralPath $f).Path
}

# VerifyOnly は署名検証のみ。証明書セレクタ不要なので先に分岐。
if ($VerifyOnly) {
    $signtool = Resolve-SignTool
    Write-Host "signtool: $signtool" -ForegroundColor DarkGray
    Write-Host "Verifying signatures ($($absFiles.Count) file(s))..." -ForegroundColor Cyan
    & $signtool verify /pa /all @absFiles
    exit $LASTEXITCODE
}

# 署名前のセレクタ検証（fail-fast）。SDK 探索より前。
if (-not ($Thumbprint -or $Subject)) {
    Write-Error "No certificate selector provided. Set VOXERA_SIGNING_THUMBPRINT (推奨) または VOXERA_SIGNING_SUBJECT、もしくは -Thumbprint/-Subject 引数。"
}

# 証明書ストアから対象を確認（YubiKey 挿入時のみ可視）。見つからなくても signtool に処理を委ねる
$cert = Resolve-Certificate -Thumb $Thumbprint -Subj $Subject
if ($cert) {
    Write-Host "Cert: $($cert.Subject)" -ForegroundColor DarkGray
    Write-Host "Thumbprint: $($cert.Thumbprint)" -ForegroundColor DarkGray
    if (-not $Thumbprint) { $Thumbprint = $cert.Thumbprint }
} else {
    Write-Warning "ストア内に該当証明書が見つかりません。YubiKey が抜けている可能性があります。signtool 経由で再検出を試みます。"
}

$signtool = Resolve-SignTool
Write-Host "signtool: $signtool" -ForegroundColor DarkGray

# signtool 引数を構築（$args は PowerShell 自動変数と衝突するため別名）
$signArgs = @("sign")
if ($Thumbprint)     { $signArgs += @("/sha1", ($Thumbprint -replace '\s', '')) }
elseif ($Subject)    { $signArgs += @("/n", $Subject) }
$signArgs += @("/fd", $HashAlg)
$signArgs += @("/tr", $TimestampUrl, "/td", $HashAlg)
if ($IntermediateCa) {
    if (-not (Test-Path -LiteralPath $IntermediateCa)) {
        Write-Error "Intermediate CA not found: $IntermediateCa"
    }
    $signArgs += @("/ac", (Resolve-Path -LiteralPath $IntermediateCa).Path)
}
$signArgs += @("/d", $Description, "/du", $Url)
# CNG/KSP（YubiKey Minidriver 経由）は cert store の鍵プロパティから自動解決されるため /csp 指定は不要
$signArgs += "/v"
$signArgs += $absFiles

Write-Host "Signing $($absFiles.Count) file(s)..." -ForegroundColor Green
& $signtool @signArgs
if ($LASTEXITCODE -ne 0) {
    Write-Error "signtool sign failed (exit $LASTEXITCODE). YubiKey が挿さっているか、PIV PIN が正しいか確認してください。"
}

if ($DualSign) {
    # 旧 Windows 互換のため SHA1 ネスト署名を追加することも将来検討可能（現状未対応）
    Write-Warning "-DualSign is reserved for future use; ignored."
}

Write-Host "Verifying..." -ForegroundColor Green
& $signtool verify /pa /all @absFiles
if ($LASTEXITCODE -ne 0) {
    Write-Error "signtool verify failed (exit $LASTEXITCODE)."
}

Write-Host "Signed OK." -ForegroundColor Green
