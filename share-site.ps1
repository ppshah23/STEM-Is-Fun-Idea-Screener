<#
  Serves the Idea Screener on a public URL so a few invited testers can try it,
  without deploying anything.

  Two local processes plus Tailscale Funnel: FastAPI on 127.0.0.1:8001, Next.js
  on 127.0.0.1:3000, and Funnel publishing Next at a permanent HTTPS address.
  Next rewrites /api/* to FastAPI (see web/next.config.ts), so only one port is
  ever exposed and the backend is unreachable from the internet directly. Every
  request arriving through Funnel passes the Basic-auth gate in web/proxy.ts.

  The URL is stable: it is this machine's Tailscale name, so the link can be
  sent once and reused. Funnel is switched off again on exit, so stopping the
  script takes the site offline rather than leaving a dead address published.

  Usage:  .\share-site.ps1            # build if needed, then serve
          .\share-site.ps1 -Rebuild   # force a fresh production build
          .\share-site.ps1 -Stop      # un-publish after a crash (see below)
  Stop with Ctrl+C.

  Ctrl+C unpublishes on the way out, but a hard kill -- closing the window,
  logging off, or the session that launched it going away -- skips that. Funnel
  then keeps advertising the address with nothing listening behind it, and
  testers get "502 Bad Gateway" instead of a site that is simply offline.
  Re-running the script heals it; `-Stop` clears it without starting anything.
#>
param(
  [int]$BackendPort = 8001,
  [int]$WebPort = 3000,
  [switch]$Rebuild,
  [switch]$Stop
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$web = Join-Path $root "web"
$py = Join-Path $root ".venv\Scripts\python.exe"

$tsCmd = Get-Command tailscale -ErrorAction SilentlyContinue
if ($tsCmd) { $ts = $tsCmd.Source } else { $ts = Join-Path $env:ProgramFiles "Tailscale\tailscale.exe" }
if (-not (Test-Path $ts)) { throw "tailscale not found at $ts" }

# Handled before any other check: the whole point of -Stop is to clean up after
# a run that died badly, so it must not depend on the venv, .env.local or the
# ports being in any particular state.
if ($Stop) {
  & $ts funnel --https=443 off 2>&1 | Out-Null
  Write-Host "Funnel off. The public address no longer answers." -ForegroundColor Yellow
  exit 0
}

if (-not (Test-Path $py)) { throw "Python venv not found at $py" }

# Credentials are read from web/.env.local so this script never becomes a
# second place the password is written down.
$envLocal = Join-Path $web ".env.local"
$siteUser = "tester"
$sitePass = ""
foreach ($line in Get-Content $envLocal) {
  if ($line -match '^\s*SITE_USER\s*=\s*(.+?)\s*$') { $siteUser = $Matches[1] }
  if ($line -match '^\s*SITE_PASSWORD\s*=\s*(.+?)\s*$') { $sitePass = $Matches[1] }
}
if (-not $sitePass) {
  throw "SITE_PASSWORD is empty in $envLocal - anyone with the link could spend your API credits. Set one and retry."
}

# The public hostname comes from Tailscale itself rather than being written
# down here, so it stays correct if the machine is ever renamed.
$tsStatus = & $ts status --json 2>$null | ConvertFrom-Json
if (-not $tsStatus -or -not $tsStatus.Self.DNSName) {
  throw "Tailscale is not logged in. Run: `"$ts`" login"
}
$publicUrl = "https://" + $tsStatus.Self.DNSName.TrimEnd('.')

$logDir = Join-Path $env:TEMP "stem-is-fun-site"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$beLog = Join-Path $logDir "backend.log"
$feLog = Join-Path $logDir "web.log"

if ($Rebuild -or -not (Test-Path (Join-Path $web ".next\BUILD_ID"))) {
  Write-Host "Building the production bundle..." -ForegroundColor Cyan
  Push-Location $web
  try { & npm run build; if ($LASTEXITCODE -ne 0) { throw "next build failed" } } finally { Pop-Location }
}

function Start-Logged($file, $argline, $workdir, $out) {
  # stdout and stderr need separate files: Start-Process refuses to point both
  # at the same path.
  Start-Process -FilePath $file -ArgumentList $argline -WorkingDirectory $workdir `
    -RedirectStandardOutput $out -RedirectStandardError "$out.err" `
    -WindowStyle Hidden -PassThru
}

function Assert-PortFree($port, $label, $flag) {
  # Without this, a leftover server from an earlier run keeps the port and the
  # readiness check below happily passes against *it* -- so the site appears to
  # work while actually serving stale code, and our own process dies silently.
  $conn = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
  if ($conn) {
    $owner = $conn[0].OwningProcess
    $proc = Get-Process -Id $owner -ErrorAction SilentlyContinue
    $who = if ($proc) { "$($proc.ProcessName) (PID $owner)" } else { "PID $owner" }
    throw "$label port $port is already in use by $who. Stop that process, or run with -$flag <other port>."
  }
}

function Wait-Http($url, $name, $timeoutSec = 90) {
  $deadline = (Get-Date).AddSeconds($timeoutSec)
  while ((Get-Date) -lt $deadline) {
    try {
      Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 5 | Out-Null
      return
    } catch {
      # A 401 from the auth gate still proves the server is up and answering.
      $r = $_.Exception.Response
      if ($r -and [int]$r.StatusCode -gt 0) { return }
    }
    Start-Sleep -Milliseconds 700
  }
  throw "$name did not come up within $timeoutSec s - check $logDir"
}

Assert-PortFree $BackendPort "Backend" "BackendPort"
Assert-PortFree $WebPort "Web" "WebPort"

$procs = @()
$funnelOn = $false
try {
  Write-Host "Starting backend  127.0.0.1:$BackendPort" -ForegroundColor Cyan
  $procs += Start-Logged $py "-m uvicorn app:app --host 127.0.0.1 --port $BackendPort" $root $beLog
  Wait-Http "http://127.0.0.1:$BackendPort/api/questionnaire" "Backend"

  Write-Host "Starting web      127.0.0.1:$WebPort" -ForegroundColor Cyan
  $procs += Start-Logged "cmd.exe" "/c npm run start -- -p $WebPort -H 127.0.0.1" $web $feLog
  Wait-Http "http://127.0.0.1:$WebPort/" "Web"

  Write-Host "Publishing via Tailscale Funnel..." -ForegroundColor Cyan
  # --bg configures the tailscaled daemon and returns, rather than holding the
  # console, so this is a setting to undo on exit -- not a process to track.
  $funnelOut = & $ts funnel --bg $WebPort 2>&1
  if ($LASTEXITCODE -ne 0) {
    throw "tailscale funnel failed:`n$($funnelOut -join "`n")"
  }
  $funnelOn = $true

  Write-Host ""
  Write-Host "===========================================================" -ForegroundColor Green
  Write-Host "  Send your testers these three lines:" -ForegroundColor Green
  Write-Host ""
  Write-Host "  Link:     $publicUrl"
  Write-Host "  Username: $siteUser"
  Write-Host "  Password: $sitePass"
  Write-Host ""
  Write-Host "===========================================================" -ForegroundColor Green
  Write-Host "  This link is permanent - send it once, reuse it every time."
  Write-Host "  Live LLM calls are ON - tester activity costs real money."
  Write-Host "  Ctrl+C takes the site offline until you run this again."
  Write-Host "  Logs: $logDir"
  Write-Host ""

  while ($true) {
    Start-Sleep -Seconds 2
    foreach ($p in $procs) {
      if ($p.HasExited) { throw "A process exited unexpectedly (PID $($p.Id)) - check $logDir" }
    }
  }
} finally {
  Write-Host ""
  Write-Host "Shutting down..." -ForegroundColor Yellow
  if ($funnelOn) {
    # Leaving Funnel up would keep the public address advertised while nothing
    # is listening behind it, so testers would meet an error page rather than
    # simply finding the site offline.
    & $ts funnel --https=443 off 2>&1 | Out-Null
  }
  foreach ($p in $procs) {
    if ($p -and -not $p.HasExited) {
      # taskkill /T because npm spawns children that would otherwise keep the
      # ports bound after this script returns.
      & taskkill /PID $p.Id /T /F 2>$null | Out-Null
    }
  }
}
