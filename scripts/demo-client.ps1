# Opens the Signed API client (the trigger page used in the demo video) with the seeded trigger URLs and secrets.
# Run after every seed (the seed rotates the signing secrets).
# Usage: .\scripts\demo-client.ps1 [-WebPort 5173] [-N 7001]
#   -N picks the ticket numbers (T-<N>, T-<N+1>, ...). Use a new N for each demo so runs start fresh.
param([int]$WebPort = 5173, [int]$N = 0)
$file = "apps/api/demo-secrets.json"
if (-not (Test-Path $file)) {
  Write-Host "No $file. Seed first:" -ForegroundColor Red
  Write-Host "  docker compose exec api python -m app.seed --with-runs"
  Write-Host "  docker compose cp api:/app/demo-secrets.json apps/api/demo-secrets.json"
  exit 1
}
if ($N -eq 0) { $N = Get-Random -Minimum 2000 -Maximum 9000 }
$d = Get-Content $file -Raw | ConvertFrom-Json
$cfg = @{ n = $N; acme = $d.acme; globex = $d.globex } | ConvertTo-Json -Depth 5 -Compress
$url = "http://localhost:$WebPort/signed-client.html#" + [Uri]::EscapeDataString($cfg)
Write-Host "Opening the Signed API client with ticket numbers starting at T-$N"
Start-Process $url
