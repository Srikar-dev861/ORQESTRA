# One command to get the demo ready: start the stack, wait for the API, seed, copy the secrets out,
# and write the Postman environment. Then open the trigger tools.
# Usage (from the repo root, Docker Desktop running):
#   .\scripts\demo-setup.ps1            # start (builds images the first time) and seed
#   .\scripts\demo-setup.ps1 -Fresh     # wipe all data first (docker compose down -v), for a clean demo
#   Ports are read from .env (API_PORT, WEB_PORT, MAIL_UI_PORT); -ApiPort / -WebPort override them.
param([switch]$Fresh, [switch]$NoBuild, [int]$ApiPort = 0, [int]$WebPort = 0)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # no download progress bar; also much faster on Windows PowerShell
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host "Created .env from .env.example" -ForegroundColor Yellow }
# Ports come from .env (API_PORT, WEB_PORT, MAIL_UI_PORT) unless given on the command line.
function EnvPort([string]$name, [int]$default) {
  if (Test-Path .env) {
    $m = Select-String -Path .env -Pattern "^\s*$name\s*=\s*(\d+)" | Select-Object -First 1
    if ($m) { return [int]$m.Matches[0].Groups[1].Value }
  }
  return $default
}
if (-not $ApiPort) { $ApiPort = EnvPort 'API_PORT' 8000 }
if (-not $WebPort) { $WebPort = EnvPort 'WEB_PORT' 5173 }
$MailPort = EnvPort 'MAIL_UI_PORT' 8025
if ($Fresh) { Write-Host "Removing old containers and data..." -ForegroundColor Cyan; docker compose down -v }
Write-Host "Starting the stack..." -ForegroundColor Cyan
if ($NoBuild) { docker compose up -d } else { docker compose up --build -d }
if ($LASTEXITCODE -ne 0) { Write-Host "docker compose failed. Is Docker Desktop running?" -ForegroundColor Red; exit 1 }
Write-Host "Waiting for the API on port $ApiPort..." -ForegroundColor Cyan
$ok = $false
for ($i = 0; $i -lt 60; $i++) {
  try { Invoke-RestMethod "http://localhost:$ApiPort/api/health" -TimeoutSec 3 | Out-Null; $ok = $true; break } catch { Start-Sleep -Seconds 2 }
}
if (-not $ok) { Write-Host "API did not answer. Check: docker compose logs api" -ForegroundColor Red; exit 1 }
Write-Host "Seeding demo data (rotates the signing secrets)..." -ForegroundColor Cyan
docker compose exec -T api python -m app.seed --with-runs
if ($LASTEXITCODE -ne 0) { Write-Host "Seed failed. Check: docker compose logs api" -ForegroundColor Red; exit 1 }
docker compose cp api:/app/demo-secrets.json apps/api/demo-secrets.json
& "$PSScriptRoot/postman-env.ps1" -Port $ApiPort
Write-Host ""
Write-Host "Ready." -ForegroundColor Green
Write-Host "  App:            http://localhost:$WebPort   (org acme: admin@acme.test, asha@acme.test, ravi@acme.test)"
Write-Host "  Emails:         http://localhost:$MailPort"
Write-Host "  Receiver log:   http://localhost:$ApiPort/demo/received"
Write-Host "Trigger it, pick one:"
Write-Host "  Browser page:   .\scripts\demo-client.ps1"
Write-Host "  PowerShell:     .\scripts\demo-triggers.ps1"
Write-Host "  Postman:        import postman\ORQESTRA.postman_collection.json and postman\ORQESTRA.postman_environment.json"
