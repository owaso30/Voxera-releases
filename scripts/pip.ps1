# リポジトリの venv 内の pip を必ず使う（グローバル pip 混入防止）
# 例: .\scripts\pip.ps1 install -r requirements.txt
#     .\scripts\pip.ps1 install pytest
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]] $Passthrough
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$pip = Join-Path $root "venv\Scripts\pip.exe"
if (-not (Test-Path $pip)) {
    Write-Error @"
venv\Scripts\pip.exe が見つかりません。リポジトリルートで次を実行してください:
  python -m venv venv
  .\venv\Scripts\Activate.ps1
  pip install -r requirements.txt
"@
    exit 1
}
& $pip @Passthrough
exit $LASTEXITCODE
