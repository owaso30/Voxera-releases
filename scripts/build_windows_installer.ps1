# Vite レンダラ + PyInstaller エンジン + Electron（dir） → Inno Setup → installer\output\Voxera-Setup-<version>.exe
# 前提: Node/npm, venv + requirements.txt, Inno Setup 6, YubiKey + SSL.com コード署名証明書
# リリース／配布用ビルドは常に Authenticode 署名必須（署名なしビルドは意図的にサポートしない）。
param(
    [switch]$SkipVersionCheck,
    [switch]$NoClean
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# 署名ヘルパ。signtool 失敗は Write-Error で停止（YubiKey 必須）。
$signScript = Join-Path $root "scripts\sign_windows.ps1"
function Invoke-VoxeraSign {
    param([string[]]$Targets, [string]$Stage)
    if (-not (Test-Path $signScript)) {
        Write-Error "Sign script not found: $signScript"
    }
    $missing = $Targets | Where-Object { -not (Test-Path -LiteralPath $_) }
    if ($missing) { Write-Error "Sign target missing: $($missing -join ', ')" }
    Write-Host "[$Stage] signing $($Targets.Count) file(s)..." -ForegroundColor Green
    # 明示的な名前付きバインディング。@splat は Mandatory+ValueFromRemainingArguments で空判定されることがある
    & $signScript -Files $Targets
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

function Assert-VoxeraSigned {
    param([string[]]$Targets, [string]$Stage)
    Write-Host "[$Stage] verifying signature(s)..." -ForegroundColor Green
    & $signScript -Files $Targets -VerifyOnly
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Signature verification failed for: $($Targets -join ', ')"
    }
}

$updaterPath = Join-Path $root "core\updater.py"
$m = Select-String -Path $updaterPath -Pattern "^APP_VERSION = '([^']+)'" | Select-Object -First 1
if (-not $m) { Write-Error "Could not parse APP_VERSION from core\updater.py" }
$appVer = $m.Matches.Groups[1].Value

if (-not $SkipVersionCheck) {
    $dePkg = Join-Path $root "desktop-electron\package.json"
    if (-not (Test-Path $dePkg)) { Write-Error "Missing desktop-electron\package.json" }
    $pjson = Get-Content -Path $dePkg -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($pjson.version -ne $appVer) {
        Write-Error "Version mismatch: core\updater.py APP_VERSION is '$appVer' but desktop-electron\package.json version is '$($pjson.version)'."
    }

    $issPath = Join-Path $root "installer\Voxera.iss"
    $iss = Get-Content -Path $issPath -Raw -Encoding UTF8
    if ($iss -notmatch '#define MyAppVersion "([^"]+)"') {
        Write-Error "Could not parse MyAppVersion from installer\Voxera.iss"
    }
    $issVer = $Matches[1]
    if ($issVer -ne $appVer) {
        Write-Error "Version mismatch: installer\Voxera.iss MyAppVersion '$issVer' vs APP_VERSION '$appVer'."
    }
}

$npm = Get-Command npm -ErrorAction SilentlyContinue
if (-not $npm) { Write-Error "npm not found. Install Node.js." }

# エンジン: electron-builder files が `../target/release/voxera-engine/**` を取り込む。
# リリースビルドでは APP_VERSION（core/updater.py）など Python 側の差分が確実に取り込まれるよう
# 毎回再ビルドする（既存の Voxera.exe を再利用すると、`Check for updates` が古い APP_VERSION で
# 動き続けて自バージョンと最新 tag の比較が壊れる）。
$ensure = Join-Path $root "scripts\ensure_windows_engine.ps1"
# ハッシュテーブル splat で確実に [switch] パラメータとして渡す
# （配列 splat は環境によって `-Force` を位置引数扱いされ、$Force=$false のままになることがある）
$ensureArgs = @{ Force = $true }
if ($NoClean) { $ensureArgs.NoClean = $true }
& $ensure @ensureArgs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# エンジン署名は electron-builder 後に win-unpacked\resources\voxera-engine\ 内で実施。
# 事前署名すると electron-builder が「署名済み EXE 検出 → 自前再署名」の経路に入り、
# winCodeSign 7z の symlink 展開（Windows では Developer Mode 必要）で失敗する。

$de = Join-Path $root "desktop-electron"
if (-not (Test-Path -LiteralPath $de)) { Write-Error "Missing $de" }
Write-Host "desktop-electron: npm run build (親 Vite + シェル tsc) + electron-builder --win dir ..." -ForegroundColor Green
Push-Location $de
try {
    if (Test-Path (Join-Path $de "package-lock.json")) { npm ci } else { npm install }
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    npm run build
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $env:CSC_IDENTITY_AUTO_DISCOVERY = "false"
    npx --yes electron-builder --config electron-builder.yml --win dir
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

# electron-builder `directories.output`（既定: `release`）
$unpacked = Join-Path $de "release\win-unpacked"
$exe = Join-Path $unpacked "Voxera.exe"
if (-not (Test-Path -LiteralPath $exe)) {
    Write-Error "Voxera.exe not found. Expected: $exe"
}

Write-Host "Patch EXE icon and version info..." -ForegroundColor Green
$node = Get-Command node -ErrorAction SilentlyContinue
if (-not $node) { Write-Error "node not found. Install Node.js." }

$icon = Join-Path $root "landing\assets\app_icon.ico"
if (-not (Test-Path -LiteralPath $icon)) {
    Write-Error "Icon not found. Expected: $icon"
}

$env:VOXERA_EXE_PATH = $exe
$env:VOXERA_ICON_PATH = $icon
$env:VOXERA_APP_VERSION = $appVer
try {
    node -e "const mod=require('rcedit'); const rcedit=mod.rcedit||mod.default||mod; const exe=process.env.VOXERA_EXE_PATH; const icon=process.env.VOXERA_ICON_PATH; const version=process.env.VOXERA_APP_VERSION; Promise.resolve(rcedit(exe,{icon,'file-version':version,'product-version':version,'version-string':{'CompanyName':'Voxera','FileDescription':'Voxera','ProductName':'Voxera','OriginalFilename':'Voxera.exe'}})).catch((e)=>{console.error(e);process.exit(1);});"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Remove-Item Env:VOXERA_EXE_PATH -ErrorAction SilentlyContinue
    Remove-Item Env:VOXERA_ICON_PATH -ErrorAction SilentlyContinue
    Remove-Item Env:VOXERA_APP_VERSION -ErrorAction SilentlyContinue
}

# rcedit 後の Voxera.exe（シェル）と、resources\voxera-engine\Voxera.exe（PyInstaller エンジン）に署名。
# 1 回の signtool 呼び出しでまとめて署名 → PIV PIN 入力 1 回で 2 ファイル分処理。
# Electron ランタイム DLL は Electron 配布元の署名を維持（再署名不要）。
$packedEngineExe = Join-Path $unpacked "resources\voxera-engine\Voxera.exe"
if (-not (Test-Path -LiteralPath $packedEngineExe)) {
    Write-Error "Packed engine exe not found. Expected: $packedEngineExe"
}
Invoke-VoxeraSign -Targets @($exe, $packedEngineExe) -Stage "shell+engine"

$iscc = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
    "${env:ProgramFiles}\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1

if (-not $iscc) {
    Write-Error "ISCC.exe not found. Install Inno Setup 6 from https://jrsoftware.org/isdl.php"
}

Write-Host "Inno Setup (installer\Voxera.iss)..." -ForegroundColor Green
& $iscc (Join-Path $root "installer\Voxera.iss")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# インストーラ EXE 自体に署名。Voxera-Setup-<version>.exe 配下に署名済み Voxera.exe / engine が同梱されている前提。
$installerExe = Join-Path $root "installer\output\Voxera-Setup-$appVer.exe"
Invoke-VoxeraSign -Targets @($installerExe) -Stage "installer"
Assert-VoxeraSigned -Targets @($exe, $packedEngineExe, $installerExe) -Stage "verify-all"

Write-Host "Done (signed)." -ForegroundColor Green
Write-Host "  $unpacked" -ForegroundColor Cyan
Write-Host "  target\release\voxera-engine\ (PyInstaller onedir → Electron に同梱)" -ForegroundColor Cyan
Write-Host "  installer\output\Voxera-Setup-$appVer.exe" -ForegroundColor Cyan
