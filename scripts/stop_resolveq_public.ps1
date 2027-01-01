<#
.SYNOPSIS
Safely stops ResolveQ public-hosting backend & Cloudflare Tunnel processes started by start_resolveq_public.ps1.
Never kills unrelated processes or Docker Desktop / Ollama.
#>
param(
    [Parameter(Mandatory = $true)][string]$RootDir
)

$LogDir = Join-Path $RootDir "logs"

foreach ($pair in @(
    @{ Name = "Cloudflare Tunnel"; File = (Join-Path $LogDir "cloudflared.pid") },
    @{ Name = "Protected Backend"; File = (Join-Path $LogDir "public_backend.pid") }
)) {
    if (Test-Path $pair.File) {
        $pidVal = (Get-Content $pair.File -Raw).Trim()
        if ($pidVal -match "^\d+$") {
            $proc = Get-Process -Id ([int]$pidVal) -ErrorAction SilentlyContinue
            if ($proc) {
                Stop-Process -Id ([int]$pidVal) -Force -ErrorAction SilentlyContinue
                Write-Host "[OK] Stopped $($pair.Name) (PID $pidVal)." -ForegroundColor Green
            } else {
                Write-Host "[INFO] $($pair.Name) (PID $pidVal) already stopped." -ForegroundColor Gray
            }
        }
        Remove-Item $pair.File -Force -ErrorAction SilentlyContinue
    } else {
        Write-Host "[INFO] No PID file for $($pair.Name)." -ForegroundColor Gray
    }
}
Write-Host "[OK] Public hosting shutdown complete." -ForegroundColor Green
exit 0
