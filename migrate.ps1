<#
.SYNOPSIS
  既存の firmware / swing-app リポジトリを bat-sensor-dev に統合する移行スクリプト。
.DESCRIPTION
  git の履歴は各サブフォルダとして保持しない（フラットコピー）。
  履歴を保持したい場合は git subtree / git filter-repo を使用すること。
#>

$ErrorActionPreference = "Stop"

$destRoot = "d:\bat-sensor-dev"
$firmwareSrc = "d:\premo-github"
$swingAppSrc = "c:\Users\225016\OneDrive - MIZUNO\premo\premo-sensor-soft-shared"

# --- firmware ---
$firmwareDest = Join-Path $destRoot "firmware"
if (Test-Path $firmwareDest) {
    Write-Host "[SKIP] firmware/ already exists" -ForegroundColor Yellow
} else {
    Write-Host "Copying firmware..." -ForegroundColor Cyan
    Copy-Item -Path $firmwareSrc -Destination $firmwareDest -Recurse -Exclude @(".git")
    # .git フォルダは Exclude で除外できないケースがあるので明示削除
    $gitDir = Join-Path $firmwareDest ".git"
    if (Test-Path $gitDir) { Remove-Item $gitDir -Recurse -Force }
    Write-Host "  -> firmware/ done" -ForegroundColor Green
}

# --- swing-app ---
$swingAppDest = Join-Path $destRoot "swing-app"
if (Test-Path $swingAppDest) {
    Write-Host "[SKIP] swing-app/ already exists" -ForegroundColor Yellow
} else {
    Write-Host "Copying swing-app..." -ForegroundColor Cyan
    Copy-Item -Path $swingAppSrc -Destination $swingAppDest -Recurse -Exclude @(".git")
    $gitDir = Join-Path $swingAppDest ".git"
    if (Test-Path $gitDir) { Remove-Item $gitDir -Recurse -Force }
    # .venv は不要
    $venvDir = Join-Path $swingAppDest ".venv"
    if (Test-Path $venvDir) { Remove-Item $venvDir -Recurse -Force }
    Write-Host "  -> swing-app/ done" -ForegroundColor Green
}

# --- git init ---
Push-Location $destRoot
if (-not (Test-Path ".git")) {
    git init
    git add .
    git commit -m "Initial commit: integrate firmware and swing-app"
    Write-Host "`nRepository initialized. Next steps:" -ForegroundColor Cyan
    Write-Host "  git remote add origin https://github.com/EPD-bat-swing-sensor/bat-sensor-dev.git"
    Write-Host "  git push -u origin main"
} else {
    Write-Host "`n.git already exists, skipping init." -ForegroundColor Yellow
}
Pop-Location

Write-Host "`nDone! Open bat-sensor-dev.code-workspace in VS Code." -ForegroundColor Green
