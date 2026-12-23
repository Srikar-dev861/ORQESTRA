# Live trigger demo in the terminal: the same 11 calls as the Signed API client and the Postman collection.
# Each call is signed like an external system would sign it (HMAC-SHA256 of "<unix time>." + body).
# It pauses before every call so you can explain what is about to happen.
#
# Usage (from the repo root, after seeding and copying demo-secrets.json):
#   .\scripts\demo-triggers.ps1                 # all steps, press Enter between them
#   .\scripts\demo-triggers.ps1 -Step 5         # only step 5
#   .\scripts\demo-triggers.ps1 -NoPause        # run straight through
#   .\scripts\demo-triggers.ps1 -ApiPort 8001   # API port; by default read from API_PORT in .env, else 8000
#   .\scripts\demo-triggers.ps1 -N 7001         # pick the ticket numbers (default: random, so every demo is fresh)
param([int]$ApiPort = 0, [int]$N = 0, [int]$Step = 0, [switch]$NoPause)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # no download progress bar; also much faster on Windows PowerShell
# Ports come from .env (API_PORT, WEB_PORT, MAIL_UI_PORT) unless given on the command line.
function EnvPort([string]$name, [int]$default) {
  if (Test-Path .env) {
    $m = Select-String -Path .env -Pattern "^\s*$name\s*=\s*(\d+)" | Select-Object -First 1
    if ($m) { return [int]$m.Matches[0].Groups[1].Value }
  }
  return $default
}
if (-not $ApiPort) { $ApiPort = EnvPort 'API_PORT' 8000 }
$file = "apps/api/demo-secrets.json"
if (-not (Test-Path $file)) {
  Write-Host "No $file. Seed first:" -ForegroundColor Red
  Write-Host "  docker compose exec api python -m app.seed --with-runs"
  Write-Host "  docker compose cp api:/app/demo-secrets.json apps/api/demo-secrets.json"
  exit 1
}
if ($N -eq 0) { $N = Get-Random -Minimum 2000 -Maximum 9000 }
$d = Get-Content $file -Raw | ConvertFrom-Json
function U($u) { $u -replace 'localhost:8000', "localhost:$ApiPort" }
$base = "http://localhost:$ApiPort"
$esc = U $d.acme.ticket_escalation
$deal = U $d.acme.deal_kickoff
$ssrf = U $d.globex.blocked_destination
$acme = $d.acme.secret
$globex = $d.globex.secret
$asha = $d.acme.asha_id
$script:statusUrl = $null

function Sign([string]$secret, [string]$body) {
  $ts = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
  $hmac = [Security.Cryptography.HMACSHA256]::new([Text.Encoding]::UTF8.GetBytes($secret))
  $sig = -join ($hmac.ComputeHash([Text.Encoding]::UTF8.GetBytes("$ts.$body")) | ForEach-Object { $_.ToString("x2") })
  "t=$ts,v1=$sig"
}
function Ticket([string]$id, [string]$priority, [string]$tier, [string]$customer) {
  @{ ticket_id = $id; priority = $priority; tier = $tier; customer = $customer; owner_id = $asha } | ConvertTo-Json -Compress
}
function Show([string]$text) {
  try { $text | ConvertFrom-Json | ConvertTo-Json -Depth 10 } catch { $text }
}
function Call([string]$method, [string]$url, [string]$body, [string]$secret, [string]$key, [switch]$sync) {
  $headers = @{}
  if ($secret) { $headers["X-Signature"] = Sign $secret $body }
  if ($key) { $headers["Idempotency-Key"] = $key }
  if ($sync) { $headers["X-Mode"] = "sync" }
  Write-Host "$method $url" -ForegroundColor DarkGray
  foreach ($h in $headers.GetEnumerator()) { Write-Host ("  {0}: {1}" -f $h.Key, $h.Value) -ForegroundColor DarkGray }
  if ($body) { Write-Host "  body: $body" -ForegroundColor DarkGray }
  try {
    $req = @{ Uri = $url; Method = $method; Headers = $headers; UseBasicParsing = $true }
    if ($method -eq "POST") { $req.Body = [Text.Encoding]::UTF8.GetBytes($body); $req.ContentType = "application/json" }
    $r = Invoke-WebRequest @req
    $code = [int]$r.StatusCode; $text = $r.Content
    if ($r.Headers["Idempotent-Replay"]) { Write-Host "  Idempotent-Replay: $($r.Headers['Idempotent-Replay'])" -ForegroundColor Cyan }
  } catch {
    $resp = $_.Exception.Response
    if (-not $resp) { Write-Host "Could not reach $url. Is the stack up? (docker compose ps)" -ForegroundColor Red; return $null }
    $code = [int]$resp.StatusCode; $text = $_.ErrorDetails.Message
  }
  $color = if ($code -lt 300) { "Green" } elseif ($code -lt 500) { "Yellow" } else { "Red" }
  Write-Host "HTTP $code" -ForegroundColor $color
  Write-Host (Show (U $text))   # the API reports its in-container port 8000; show the published one
  try { $j = $text | ConvertFrom-Json; if ($j.status_url) { $script:statusUrl = U $j.status_url }; return $j } catch { return $null }
}

$steps = @(
  @{ t = "Sync trigger, high priority"; say = "Waits for the result. High priority opens an incident and then waits for Asha, so the reply says paused."
     run = { Call POST $esc (Ticket "T-$N" "high" "pro" "Initech") $acme "T-$N" -sync | Out-Null } },
  @{ t = "Async trigger"; say = "No X-Mode header: 202 Accepted at once, with a run id. The worker does the work in the background."
     run = { $script:first = Call POST $esc (Ticket "T-$($N+1)" "high" "pro" "Initech") $acme "T-$($N+1)" } },
  @{ t = "Same request again, same Idempotency-Key"; say = "Like a cloakroom token: the SAME run id comes back. No duplicate run."
     run = { $j = Call POST $esc (Ticket "T-$($N+1)" "high" "pro" "Initech") $acme "T-$($N+1)"
             if ($j -and $script:first -and $j.run_id -eq $script:first.run_id) { Write-Host "Same run_id as step 2: no duplicate." -ForegroundColor Cyan } } },
  @{ t = "Same key, different body"; say = "Reusing a key for a different request is refused: 409 conflict."
     run = { Call POST $esc '{"ticket_id":"T-9999"}' $acme "T-$($N+1)" | Out-Null } },
  @{ t = "Acme workflow signed with the Globex secret"; say = "One company can never start another company's workflow: 401."
     run = { Call POST $esc (Ticket "T-$($N+2)" "high" "pro" "Initech") $globex "T-$($N+2)" -sync | Out-Null } },
  @{ t = "No signature at all"; say = "No X-Signature header: 401."
     run = { Call POST $esc (Ticket "T-$($N+3)" "high" "pro" "Initech") $null "T-$($N+3)" -sync | Out-Null } },
  @{ t = "Low priority: the false branch"; say = "Condition is false, so it auto-acknowledges and finishes at once. auto_ack shows the outside system's real reply."
     run = { Call POST $esc (@{ ticket_id = "T-$($N+4)"; priority = "low"; tier = "free"; customer = "Hooli" } | ConvertTo-Json -Compress) $acme "T-$($N+4)" -sync | Out-Null } },
  @{ t = "Parallel branches: deal kickoff"; say = "Updates the CRM, then opens the Legal and Finance reviews at the same time."
     run = { Call POST $deal (@{ deal_id = "D-$N"; customer = "Initech"; value = 250000 } | ConvertTo-Json -Compress) $acme "D-$N" -sync | Out-Null } },
  @{ t = "Run status, signed GET"; say = "How an async caller checks later: the status_url from the last trigger, signed with an empty body."
     run = { if (-not $script:statusUrl) { Write-Host "Run a trigger step first." -ForegroundColor Yellow } else { Call GET $script:statusUrl "" $acme | Out-Null } } },
  @{ t = "Demo receiver: what the workflows called"; say = "Every outbound webhook call the built-in receiver got, newest first (showing 3)."
     run = { try { $r = Invoke-RestMethod "$base/demo/received"; $r | Select-Object -First 3 | ConvertTo-Json -Depth 6 } catch { Write-Host "Could not reach $base/demo/received" -ForegroundColor Red } } },
  @{ t = "SSRF: workflow calling the cloud metadata address"; say = "This workflow tries to call 169.254.169.254. The worker refuses before connecting: ssrf_blocked."
     run = { Call POST $ssrf '{"note":"try metadata"}' $globex "SSRF-$N" -sync | Out-Null } }
)

Write-Host "ORQESTRA trigger demo   API $base   tickets start at T-$N" -ForegroundColor Cyan
for ($i = 0; $i -lt $steps.Count; $i++) {
  if ($Step -and $Step -ne ($i + 1)) { continue }
  $s = $steps[$i]
  Write-Host ""
  Write-Host ("[{0}/{1}] {2}" -f ($i + 1), $steps.Count, $s.t) -ForegroundColor Cyan
  Write-Host $s.say
  if (-not $NoPause -and -not $Step) { Read-Host "Press Enter to send" | Out-Null }
  & $s.run
}
Write-Host ""
Write-Host "Done. Now open the app: log in as asha@acme.test to approve or reject T-$N, and see every run under Run history." -ForegroundColor Cyan
