# Build a ZIP archive for Vector.co.jp submission (installer + user documentation).
# Prerequisite: installer\output\Voxera-Setup-<version>.exe (from build_windows_installer.ps1)
#
# Usage:
#   .\scripts\build_vector_package.ps1
#   .\scripts\build_vector_package.ps1 -Version 1.0.0

param(
    [string]$Version = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent

function Get-AppVersion {
    param([string]$RootPath)
    if ($Version) { return $Version }
    $iss = Join-Path $RootPath "installer\Voxera.iss"
    if (-not (Test-Path $iss)) { throw "installer\Voxera.iss not found" }
    $m = Select-String -Path $iss -Pattern '#define MyAppVersion "([^"]+)"' | Select-Object -First 1
    if (-not $m) { throw "Could not parse MyAppVersion from installer\Voxera.iss" }
    return $m.Matches.Groups[1].Value
}

$ver = Get-AppVersion -RootPath $root
$setupName = "Voxera-Setup-$ver.exe"
$setupPath = Join-Path $root "installer\output\$setupName"
$vectorDir = Join-Path $root "installer\vector"
$outDir = Join-Path $root "installer\output"
$zipName = "Voxera-Vector-$ver.zip"
$zipPath = Join-Path $outDir $zipName

if (-not (Test-Path $setupPath)) {
    throw "Installer not found: $setupPath`nRun .\scripts\build_windows_installer.ps1 first."
}

foreach ($doc in @("README.txt", "README.html")) {
    $p = Join-Path $vectorDir $doc
    if (-not (Test-Path $p)) { throw "Missing documentation: $p" }
}

if (-not (Test-Path $outDir)) { New-Item -ItemType Directory -Path $outDir | Out-Null }

$staging = Join-Path $env:TEMP "voxera-vector-$ver"
if (Test-Path $staging) { Remove-Item -Recurse -Force $staging }
New-Item -ItemType Directory -Path $staging | Out-Null

Copy-Item $setupPath (Join-Path $staging $setupName)
Copy-Item (Join-Path $vectorDir "README.txt") $staging
Copy-Item (Join-Path $vectorDir "README.html") $staging

if (Test-Path $zipPath) { Remove-Item -Force $zipPath }
Compress-Archive -Path (Join-Path $staging "*") -DestinationPath $zipPath -CompressionLevel Optimal
Remove-Item -Recurse -Force $staging

$sizeMb = [math]::Round((Get-Item $zipPath).Length / 1MB, 1)
Write-Host "Vector package created: $zipPath ($sizeMb MB)"
Write-Host "Contents:"
Write-Host "  - $setupName"
Write-Host "  - README.txt"
Write-Host "  - README.html"
Write-Host ""
Write-Host "Upload this ZIP via Vector file registration (差し替え登録)."
Write-Host "Update public filename to: Voxera-Vector-$ver.zip (if required)."
