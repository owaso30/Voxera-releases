# PyInstaller: Voxera_engine_windows.spec → target\release\voxera-engine\ (onedir)
# desktop-electron の electron-builder `files` が同パスを取り込む（build_* が呼び出し）。
param(
    [switch]$NoClean,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$engineOut = Join-Path $root "target\release\voxera-engine\Voxera.exe"
if (-not $Force -and (Test-Path $engineOut)) {
    Write-Host "Engine already present: $engineOut" -ForegroundColor Cyan
    # return だと子スクリプトが LASTEXITCODE を更新せず、直前の cargo 等の失敗コードが親に残る
    exit 0
}

$pyi = Join-Path $root "venv\Scripts\pyinstaller.exe"
if (-not (Test-Path $pyi)) {
    Write-Error "venv\Scripts\pyinstaller.exe not found. Create venv and: pip install -r requirements.txt"
}

$releaseDir = Join-Path $root "target\release"
New-Item -ItemType Directory -Force -Path $releaseDir | Out-Null
$spec = Join-Path $root "Voxera_engine_windows.spec"
# COLLECT 前の上書き確認を出さない（build_* は非対話想定）。-NoClean 時は --clean なし
$pyArgs = @("--distpath", $releaseDir, "--noconfirm")
if (-not $NoClean) { $pyArgs += "--clean" }
$pyArgs += $spec

Write-Host "PyInstaller → target\release\voxera-engine\ ..." -ForegroundColor Green
Push-Location $root
try {
    & $pyi @pyArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally { Pop-Location }

if (-not (Test-Path $engineOut)) {
    Write-Error "target\release\voxera-engine\Voxera.exe was not produced."
}
exit 0
