param(
    [Parameter(Mandatory = $true)][string]$RootDir,
    [switch]$Force
)

$ErrorActionPreference = 'Continue'
$BackendPort = 8001
$FrontendPort = 3001
$BackendUrl = "http://127.0.0.1:$BackendPort"

function Ok($msg)   { Write-Host "[OK]    $msg" -ForegroundColor Green }
function Info($msg) { Write-Host "[INFO]  $msg" -ForegroundColor Cyan }
function Warn($msg) { Write-Host "[WARN]  $msg" -ForegroundColor Yellow }

Write-Host ""
Write-Host "=== ResolveQ Safe Shutdown ===" -ForegroundColor White

# 1. Check for actively running investigations before stopping backend!
$activeCount = 0
try {
    $list = Invoke-RestMethod -Uri "$BackendUrl/api/investigations?limit=30" -TimeoutSec 4 -ErrorAction Stop
    $terminal = @('COMPLETED', 'FAILED', 'CANCELLED', 'HUMAN_INTERVENTION_REQUIRED', 'AWAITING_APPROVAL')
    $active = @($list.investigations | Where-Object { $terminal -notcontains $_.status })
    $activeCount = $active.Count
} catch {}

if ($activeCount -gt 0 -and -not $Force) {
    Warn "$activeCount active investigation(s) are currently running."
    Write-Host "        Wait for them to finish or cancel them in the UI before stopping ResolveQ."
    exit 10
}

function Stop-VerifiedPortProcess($port, $label, $cmdMatchRegex) {
    $conn = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $conn) {
        Info "$label (port $port) is not running."
        return $true
    }
    $targetPid = [int]$conn.OwningProcess
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$targetPid" -ErrorAction SilentlyContinue
    if (-not $proc) {
        Warn "Could not inspect PID $targetPid on port $port — leaving it running."
        return $false
    }
    $cmdLine = [string]$proc.CommandLine
    if ($cmdLine -notmatch $cmdMatchRegex) {
        Warn "Port $port is owned by PID $targetPid ($($proc.Name)), which does not match ResolveQ server signature — refusing to stop it."
        return $false
    }
    try {
        Stop-Process -Id $targetPid -Force -ErrorAction Stop
        Start-Sleep -Milliseconds 600
        $still = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
        if (-not $still) {
            Ok "Stopped $label (PID $targetPid, port $port)"
            return $true
        }
        Warn "$label port $port still listening after stop request."
        return $false
    } catch {
        Warn "Failed to stop PID ${targetPid}: $($_.Exception.Message)"
        return $false
    }
}

$bOk = Stop-VerifiedPortProcess -port $BackendPort -label 'ResolveQ Backend' -cmdMatchRegex 'resolveq|run\.py|uvicorn.*8001'
$fOk = Stop-VerifiedPortProcess -port $FrontendPort -label 'ResolveQ Frontend' -cmdMatchRegex 'resolveq|vite|3001'

Info "Preserved resolveq.db, evidence/, Docker Desktop, Ollama, and TestQ."
if ($bOk -and $fOk) { exit 0 } else { exit 1 }
