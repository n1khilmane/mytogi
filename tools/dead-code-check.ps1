# tools/dead-code-check.ps1 — repeatable dead-code sweep. REPORT-ONLY: never deletes anything.
# Run from repo root:  .\tools\dead-code-check.ps1
# Every hit is a CANDIDATE — verify per docs/rollout-plans/01-detection-test-suite.md
# (grep the symbol repo-wide + grep tests/fixtures/replay/ for coverage) before deleting.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot

Write-Host "== Dashboard: knip ==" -ForegroundColor Cyan
Push-Location $root
npx knip
Write-Host "== Dashboard: tsc ==" -ForegroundColor Cyan
# Bare `tsc --noEmit` is a NO-OP here (solution-style root tsconfig) — target app config.
npx tsc -p tsconfig.app.json --noEmit
Write-Host "== Dashboard: eslint ==" -ForegroundColor Cyan
npx eslint .
Pop-Location

Write-Host "== Chrome extension: knip + tsc + eslint ==" -ForegroundColor Cyan
Push-Location (Join-Path $root "chrome-extension")
npx knip
npx tsc --noEmit
npx eslint .
Pop-Location

Write-Host "== Backend: ruff ==" -ForegroundColor Cyan
Push-Location (Join-Path $root "backend")
& .\.venv\Scripts\python.exe -m ruff check .
Write-Host "== Backend: vulture (min-confidence 80) ==" -ForegroundColor Cyan
& .\.venv\Scripts\python.exe -m vulture app scripts db_init.py .vulture_whitelist.py --min-confidence 80
Write-Host "== Backend: deptry ==" -ForegroundColor Cyan
& .\.venv\Scripts\python.exe -m deptry .
Pop-Location
