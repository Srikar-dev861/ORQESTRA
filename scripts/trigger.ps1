# Sends a signed trigger to a workflow, the same way an external system would.
# Usage: .\scripts\trigger.ps1 -Url <trigger url> -Secret <signing secret> -Body '{"ticket_id":"T-1"}' [-Key idem-1] [-Sync]
param(
  [Parameter(Mandatory)] [string]$Url,
  [Parameter(Mandatory)] [string]$Secret,
  [Parameter(Mandatory)] [string]$Body,
  [string]$Key,
  [switch]$Sync
)
$ts = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
$bytes = [Text.Encoding]::UTF8.GetBytes($Body)
$hmac = [Security.Cryptography.HMACSHA256]::new([Text.Encoding]::UTF8.GetBytes($Secret))
$sig = -join ($hmac.ComputeHash([Text.Encoding]::UTF8.GetBytes("$ts.") + $bytes) | ForEach-Object { $_.ToString("x2") })
$headers = @{ "X-Signature" = "t=$ts,v1=$sig" }
if ($Key) { $headers["Idempotency-Key"] = $Key }
if ($Sync) { $headers["X-Mode"] = "sync" }
try {
  $r = Invoke-WebRequest -Uri $Url -Method Post -Body $bytes -ContentType "application/json" -Headers $headers -UseBasicParsing
  Write-Host "HTTP $($r.StatusCode)"; $r.Content
} catch {
  $resp = $_.Exception.Response
  if ($resp) { Write-Host "HTTP $([int]$resp.StatusCode)"; $_.ErrorDetails.Message } else { throw }
}
