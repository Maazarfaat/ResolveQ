<#
.SYNOPSIS
Starts ResolveQ backend in strictly protected PUBLIC_MODE=true and attaches
a Cloudflare Tunnel (named tunnel when configured, or explicit -QuickTunnel
for controlled temporary testing). Never exposes Docker, Ollama, or SQLite.
Compatible with Windows PowerShell 5.1.
#>
param(
    [Parameter(Mandatory = $true)][string]$RootDir,
    [string]$TunnelName = "",
    [switch]$QuickTunnel
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Continue"

$EnvFile = Join-Path $RootDir ".env"
if (-not (Test-Path $EnvFile)) {
    Write-Host "[FAIL] Missing .env file. Copy .env.example to .env and configure PUBLIC_MODE, AUTH_SECRET, ADMIN_PASSWORD, and CORS_ALLOWED_ORIGINS first." -ForegroundColor Red
    exit 1
}

$envLines = Get-Content $EnvFile -Encoding UTF8
function Get-EnvVal([string]$Key) {
    foreach ($line in $envLines) {
        if ($line -match "^\s*$Key\s*=\s*(.*)$") {
            return $Matches[1].Trim()
        }
    }
    return ""
}

$pubMode = (Get-EnvVal "PUBLIC_MODE").ToLower()
$authSec = Get-EnvVal "AUTH_SECRET"
$adminPw = Get-EnvVal "ADMIN_PASSWORD"
$cors    = Get-EnvVal "CORS_ALLOWED_ORIGINS"

if ($pubMode -ne "true") {
    Write-Host "[FAIL] Refusing to start public tunnel: PUBLIC_MODE is not 'true' in .env." -ForegroundColor Red
    exit 2
}
if ($authSec.Length -lt 24) {
    Write-Host "[FAIL] Refusing to start public tunnel: AUTH_SECRET must be at least 24 random characters in .env." -ForegroundColor Red
    exit 2
}
if ($adminPw.Length -lt 10) {
    Write-Host "[FAIL] Refusing to start public tunnel: ADMIN_PASSWORD must be at least 10 characters in .env." -ForegroundColor Red
    exit 2
}
if (-not $cors -or $cors -match "\*") {
    Write-Host "[FAIL] Refusing to start public tunnel: CORS_ALLOWED_ORIGINS must specify explicit HTTPS origin(s) with no wildcard '*'." -ForegroundColor Red
    exit 2
}

$cf = Get-Command cloudflared -ErrorAction SilentlyContinue
if (-not $cf) {
    Write-Host "[FAIL] cloudflared is not installed." -ForegroundColor Red
    Write-Host "       Install via official winget package: winget install --id Cloudflare.cloudflared" -ForegroundColor Yellow
    exit 3
}

$VenvPy = Join-Path $RootDir "backend\.venv\Scripts\python.exe"
$BackendRun = Join-Path $RootDir "backend\run.py"
$LogDir = Join-Path $RootDir "logs"
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }

# Start backend bound ONLY to 127.0.0.1:8001 (never 0.0.0.0!)
Write-Host "[INFO] Starting protected ResolveQ backend on 127.0.0.1:8001 (PUBLIC_MODE=true)..." -ForegroundColor Cyan
$beProc = Start-Process -FilePath $VenvPy -ArgumentList "`"$BackendRun`"" -WorkingDirectory (Join-Path $RootDir "backend") -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $LogDir "public_backend_stdout.log") -RedirectStandardError (Join-Path $LogDir "public_backend_stderr.log")
Set-Content -Path (Join-Path $LogDir "public_backend.pid") -Value $beProc.Id

$ready = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    try {
        $st = Invoke-RestMethod -Uri "http://127.0.0.1:8001/api/auth/mode" -TimeoutSec 2 -ErrorAction Stop
        if ($st.public_mode -eq $true -and $st.requires_auth -eq $true) {
            $ready = $true
            break
        }
    } catch {}
}

if (-not $ready) {
    Write-Host "[FAIL] Protected backend did not confirm PUBLIC_MODE=true within 30s. Stopping backend PID $($beProc.Id)." -ForegroundColor Red
    Stop-Process -Id $beProc.Id -Force -ErrorAction SilentlyContinue
    exit 4
}
Write-Host "[OK] Protected backend verified online (auth required, local repos disabled)." -ForegroundColor Green

# Start Cloudflare Tunnel pointing ONLY to http://127.0.0.1:8001
if ($TunnelName) {
    Write-Host "[INFO] Starting managed Cloudflare Tunnel '$TunnelName' -> http://127.0.0.1:8001" -ForegroundColor Cyan
    $cfArgs = @("tunnel", "run", $TunnelName)
} elseif ($QuickTunnel) {
    Write-Host "[WARN] Starting temporary quick tunnel (testing only — hostname changes on restart)." -ForegroundColor Yellow
    $cfArgs = @("tunnel", "--url", "http://127.0.0.1:8001", "--no-autoupdate")
} else {
    Write-Host "[FAIL] Specify -TunnelName <name> (managed tunnel) or -QuickTunnel (temporary test)." -ForegroundColor Red
    Stop-Process -Id $beProc.Id -Force -ErrorAction SilentlyContinue
    exit 5
}

$cfProc = Start-Process -FilePath $cf.Source -ArgumentList $cfArgs -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $LogDir "cloudflared_stdout.log") -RedirectStandardError (Join-Path $LogDir "cloudflared_stderr.log")
Set-Content -Path (Join-Path $LogDir "cloudflared.pid") -Value $cfProc.Id
Write-Host "[OK] Cloudflare Tunnel started (PID $($cfProc.Id)). Check logs\cloudflared_stderr.log for tunnel hostname/status." -ForegroundColor Green
Write-Host "[INFO] Stop cleanly anytime with: .\STOP_RESOLVEQ_PUBLIC.bat" -ForegroundColor Cyan
exit 0
