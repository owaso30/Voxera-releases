# Create or update a GitHub Release on Voxera-releases and upload Windows assets.
# Windows ビルド（PyInstaller + Inno）は配布アセット生成としてローカル / CI で実行。
#
# Prerequisite: gh auth. Version must match core/updater.py, desktop-electron/package.json, installer/Voxera.iss.
param(
    [Parameter(Mandatory = $true)]
    [string]$Version,
    [switch]$Build,
    [Parameter(Mandatory = $true)]
    [string]$NotesFile,
    [switch]$Draft,
    [string]$Repo = "owaso30/Voxera-releases",
    [switch]$SkipVersionCheck
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$ver = $Version.Trim()
if ($ver.StartsWith("v")) { $ver = $ver.Substring(1) }
$tag = "v$ver"

if (-not $SkipVersionCheck) {
    $updaterPath = Join-Path $root "core\updater.py"
    $m = Select-String -Path $updaterPath -Pattern "^APP_VERSION = '([^']+)'" | Select-Object -First 1
    if (-not $m) { Write-Error "Could not parse APP_VERSION from core\updater.py" }
    $appVer = $m.Matches.Groups[1].Value
    if ($appVer -ne $ver) {
        Write-Error "core\updater.py APP_VERSION is '$appVer' but -Version is '$ver'. Align them or pass -SkipVersionCheck."
    }

    $issPath = Join-Path $root "installer\Voxera.iss"
    $iss = Get-Content -Path $issPath -Raw -Encoding UTF8
    if ($iss -notmatch '#define MyAppVersion "([^"]+)"') {
        Write-Error "Could not parse MyAppVersion from installer\Voxera.iss"
    }
    $issVer = $Matches[1]
    if ($issVer -ne $ver) {
        Write-Error "installer\Voxera.iss MyAppVersion is '$issVer' but -Version is '$ver'. Align them or pass -SkipVersionCheck."
    }

    $dePkgPath = Join-Path $root "desktop-electron\package.json"
    $pjson = Get-Content -Path $dePkgPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($pjson.version -ne $ver) {
        Write-Error "desktop-electron\package.json version is '$($pjson.version)' but -Version is '$ver'."
    }
}

if ($Build) {
    $buildScript = Join-Path $root "scripts\build_windows_installer.ps1"
    if (-not (Test-Path $buildScript)) { Write-Error "Missing $buildScript" }
    if ($SkipVersionCheck) {
        & $buildScript -SkipVersionCheck
    } else {
        & $buildScript
    }
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

$nf = $NotesFile
if (-not [System.IO.Path]::IsPathRooted($nf)) { $nf = Join-Path $root $nf }
if (-not (Test-Path $nf)) { Write-Error "Notes file not found: $nf" }

$gh = Get-Command gh -ErrorAction SilentlyContinue
if (-not $gh) {
    Write-Error "GitHub CLI (gh) not found. winget install GitHub.cli"
}

$releaseArgs = @(
    "release", "create", $tag,
    "--repo", $Repo,
    "--title", $tag,
    "--notes-file", $nf
)
if ($Draft) {
    $releaseArgs += "--draft"
}

# gh は未作成リリースで stderr に "release not found" を出し、終了コード 1 を返す。
# Windows PowerShell 5.1 では $ErrorActionPreference = Stop のとき、この stderr が
# NativeCommandError になり、2>$null でもスクリプト全体が止まる。存在確認だけ Continue にする。
function Test-GhReleaseExists {
    param(
        [Parameter(Mandatory = $true)][string]$Tag,
        [Parameter(Mandatory = $true)][string]$RepoName
    )
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $null = & gh release view $Tag --repo $RepoName --json tagName 2>&1
        return ($LASTEXITCODE -eq 0)
    } finally {
        $ErrorActionPreference = $prevEap
    }
}

# HTTP 422 "Release.tag_name already exists" — create は失敗するので、既存なら本文だけ差し替える
if (Test-GhReleaseExists -Tag $tag -RepoName $Repo) {
    Write-Host "Release $tag already exists on $Repo; updating notes only..." -ForegroundColor Yellow
    # --draft は新規 create のみ。既存リリースを誤って下書きに落とさないよう edit では付けない
    & gh release edit $tag --repo $Repo --notes-file $nf
} else {
    Write-Host "Creating GitHub release $tag on $Repo (notes only, no assets)..." -ForegroundColor Green
    & gh @releaseArgs
}
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$setup = Join-Path $root "installer\output\Voxera-Setup-$ver.exe"
$portable = Join-Path $root "desktop-electron\release\win-unpacked\Voxera.exe"
if (-not (Test-Path $setup)) { Write-Error "Missing installer: $setup" }
if (-not (Test-Path $portable)) { Write-Error "Missing Voxera.exe: $portable" }

Write-Host "Uploading release assets for $tag..." -ForegroundColor Green
& gh release upload $tag --repo $Repo --clobber `
    "$setup#Voxera-Setup-$ver.exe" `
    "$portable#Voxera.exe"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Done. View: https://github.com/$Repo/releases/tag/$tag" -ForegroundColor Green
