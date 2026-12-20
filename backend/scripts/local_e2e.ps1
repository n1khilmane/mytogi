# Rollout 06 local E2E stack — throwaway DB, no Gmail scan, no Gemini.
#
#   cd backend
#   .\scripts\local_e2e.ps1 up                      # containers + migrate + seed (fake ids) + API on :3001
#   .\scripts\local_e2e.ps1 seed -Email you@gmail.com -Message "msg-f:…" -Thread "thread-f:…" [-Checking]
#   .\scripts\local_e2e.ps1 api                     # (re)start just the API in this window
#   .\scripts\local_e2e.ps1 down                    # stop containers (DB data is tmpfs → gone)
#
# Uses the pytest Postgres container (togi-postgres-test, :15433, tmpfs) with its own
# `togi_e2e` database and the repo's redis container. Nothing here touches .env.
param(
  [Parameter(Position = 0)][ValidateSet('up', 'api', 'seed', 'down')][string]$Cmd = 'up',
  [string]$Email = 'dev@togi.example',
  [string]$Message,
  [string]$Thread,
  [switch]$Checking
)
$ErrorActionPreference = 'Stop'
$Backend = Split-Path -Parent $PSScriptRoot
$Py = Join-Path $Backend '.venv\Scripts\python.exe'
if (-not (Test-Path $Py)) { $Py = 'D:\Projects\togi\togi\backend\.venv\Scripts\python.exe' }
$Alembic = Join-Path (Split-Path $Py) 'alembic.exe'
$Uvicorn = Join-Path (Split-Path $Py) 'uvicorn.exe'

$env:DATABASE_URL = 'postgresql://togi:test_password@localhost:15433/togi_e2e'
$env:JWT_SECRET = 'local-e2e-not-a-secret'
$env:GOOGLE_CLIENT_ID = 'x'; $env:GOOGLE_CLIENT_SECRET = 'x'
$env:GOOGLE_REDIRECT_URI = 'http://localhost:3001/api/auth/google/callback'
$env:REDIS_URL = 'redis://localhost:6379/14'
$env:GEMINI_API_KEY = 'invalid-local-never-billed'
$env:FRONTEND_URL = 'http://localhost:8080'
$env:ENABLE_COMPOSITION_V22 = 'true'   # sidebar read path (droplet has it on)
$env:ENABLE_UI_V14 = 'true'            # rollout 06 display enrichment + people/display/field-change routes
$env:ENABLE_DETECTION_STATUS = 'true'  # "Checking…" marker

function Start-Containers {
  docker start togi-postgres-test togi-redis | Out-Null
  $tries = 0
  do { Start-Sleep -Seconds 1; $tries++; docker exec togi-postgres-test pg_isready -U togi -d togi_test *> $null } until ($LASTEXITCODE -eq 0 -or $tries -gt 30)
  $exists = docker exec togi-postgres-test psql -U togi -d togi_test -Atc "select 1 from pg_database where datname='togi_e2e'"
  if ($exists -ne '1') { docker exec togi-postgres-test psql -U togi -d togi_test -c 'create database togi_e2e' | Out-Null }
}

function Invoke-Seed {
  $args = @('scripts/seed_ui_v14_local.py', '--email', $Email, '--reset')
  if ($Message) { $args += @('--message', $Message) }
  if ($Thread) { $args += @('--thread', $Thread) }
  if ($Checking) { $args += '--checking' }
  & $Py @args
}

Set-Location $Backend
switch ($Cmd) {
  'up' {
    Start-Containers
    & $Alembic upgrade head
    Invoke-Seed
    Write-Host "`nAPI starting on http://localhost:3001 (Ctrl+C stops it; containers keep running)"
    & $Uvicorn app.main:socket_app --host 127.0.0.1 --port 3001
  }
  'api' { & $Uvicorn app.main:socket_app --host 127.0.0.1 --port 3001 }
  'seed' { Invoke-Seed }
  'down' { docker stop togi-postgres-test togi-redis }
}
