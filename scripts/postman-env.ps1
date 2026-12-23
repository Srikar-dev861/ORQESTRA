# Writes postman/ORQESTRA.postman_environment.json from apps/api/demo-secrets.json (run after every seed).
# Usage: .\scripts\postman-env.ps1 [-Port 8000] [-N 5001]   (port defaults to API_PORT in .env, else 8000)
param([int]$Port = 0, [int]$N = 5001)
# Ports come from .env (API_PORT, WEB_PORT, MAIL_UI_PORT) unless given on the command line.
function EnvPort([string]$name, [int]$default) {
  if (Test-Path .env) {
    $m = Select-String -Path .env -Pattern "^\s*$name\s*=\s*(\d+)" | Select-Object -First 1
    if ($m) { return [int]$m.Matches[0].Groups[1].Value }
  }
  return $default
}
if (-not $Port) { $Port = EnvPort 'API_PORT' 8000 }
$d = Get-Content apps/api/demo-secrets.json | ConvertFrom-Json
function U($u) { $u -replace 'localhost:8000', "localhost:$Port" }
$vals = [ordered]@{
  base = "http://localhost:$Port"; host = "localhost:$Port"; n = "$N"
  acme_secret = $d.acme.secret; globex_secret = $d.globex.secret; asha_id = $d.acme.asha_id
  acme_ticket_escalation = U $d.acme.ticket_escalation; acme_deal_kickoff = U $d.acme.deal_kickoff
  globex_blocked_destination = U $d.globex.blocked_destination
  last_run_id = ""; last_status_url = ""
}
$env = @{ name = "ORQESTRA local"; values = @($vals.GetEnumerator() | ForEach-Object {
  @{ key = $_.Key; value = $_.Value; enabled = $true; type = $(if ($_.Key -like '*secret') { 'secret' } else { 'default' }) } }) }
New-Item -ItemType Directory -Force postman | Out-Null
# Written without a byte-order mark so every Postman version imports it.
[IO.File]::WriteAllText((Join-Path (Get-Location) 'postman/ORQESTRA.postman_environment.json'), ($env | ConvertTo-Json -Depth 5))
Write-Host "Wrote postman/ORQESTRA.postman_environment.json. Import it in Postman with the collection."
