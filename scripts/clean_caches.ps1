# リポジトリ内の典型的なキャッシュ（再生成可）を削除
# venv / .git 配下は触らない（仮想環境 site-packages の大量パースを避ける）
# 大きいビルド成果: .\scripts\clean_caches.ps1 -IncludeBuildOutput
param(
  [switch] $IncludeBuildOutput
)
$ErrorActionPreference = "SilentlyContinue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$removed = [System.Collections.Generic.List[string]]::new()

function Rm-IfExists($path) {
  if (Test-Path -LiteralPath $path) {
    [void]$removed.Add($path)
    Remove-Item -LiteralPath $path -Recurse -Force
  }
}

function In-VenvOrGit($p) {
  return $p -match '[\\/](\.git|venv|env|ENV)[\\/]' -or $p -match '[\\/]node_modules[\\/]'
}

# Python / テスト（venv・node_modules 除く）
$pyDirs = @('__pycache__', '.pytest_cache', '.ruff_cache', '.mypy_cache', 'htmlcov', '.tox', '.hypothesis')
foreach ($d in $pyDirs) {
  Get-ChildItem -Path $root -Recurse -Directory -Filter $d -Force |
    Where-Object { -not (In-VenvOrGit $_.FullName) } |
    ForEach-Object { Rm-IfExists $_.FullName }
}
Get-ChildItem -Path $root -Recurse -File -Filter ".coverage" -Force |
  Where-Object { -not (In-VenvOrGit $_.FullName) } | ForEach-Object { Rm-IfExists $_.FullName }
Get-ChildItem -Path $root -Recurse -File -Filter "coverage.xml" -Force |
  Where-Object { -not (In-VenvOrGit $_.FullName) } | ForEach-Object { Rm-IfExists $_.FullName }
Get-ChildItem -Path $root -Recurse -File -Filter "*.pyc" -Force |
  Where-Object { -not (In-VenvOrGit $_.FullName) } | ForEach-Object { Rm-IfExists $_.FullName }
Get-ChildItem -Path $root -Recurse -File -Filter "*.pyo" -Force |
  Where-Object { -not (In-VenvOrGit $_.FullName) } | ForEach-Object { Rm-IfExists $_.FullName }

# Vite
Rm-IfExists (Join-Path $root ".vite")

# npm / 各種ツール（node_modules 配下 .cache）
Get-ChildItem -Path $root -Recurse -Directory -Filter ".cache" -Force |
  Where-Object { $_.FullName -match "node_modules" } |
  ForEach-Object { Rm-IfExists $_.FullName }

if ($IncludeBuildOutput) {
  Rm-IfExists (Join-Path $root "dist")
  Rm-IfExists (Join-Path $root "target")
  Rm-IfExists (Join-Path $root "desktop-electron\dist")
  Rm-IfExists (Join-Path $root "desktop-electron\release")
}

Write-Host "Removed $($removed.Count) path(s). Sample:"
$removed | Select-Object -First 25 | ForEach-Object { Write-Host "  $_" }
if ($removed.Count -gt 25) { Write-Host "  ... and $($removed.Count - 25) more" }
