<#
.SYNOPSIS
Builds ResolveQ standalone sandbox images with unique non-destructive tags.
Compatible with Windows PowerShell 5.1. Explicitly checks $LASTEXITCODE after
every docker command and verifies every built image via docker image inspect.
Never overwrites or removes existing working images or containers.
#>
param(
    [string]$TagSuffix = "standalone-test"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Continue"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

$Builds = @(
    @{
        Name       = "Python sandbox"
        Dockerfile = "sandbox/Dockerfile.python"
        Image      = "resolveq-sandbox-python:$TagSuffix"
    },
    @{
        Name       = "Python + Browser sandbox"
        Dockerfile = "sandbox/Dockerfile.python-browser"
        Image      = "resolveq-sandbox-python-browser:$TagSuffix"
    },
    @{
        Name       = "Node.js + Browser sandbox"
        Dockerfile = "sandbox/Dockerfile.node"
        Image      = "resolveq-sandbox-node:$TagSuffix"
    }
)

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host "[FAIL] docker CLI not found on PATH." -ForegroundColor Red
    exit 1
}

$null = (& docker info --format "{{.ServerVersion}}" 2>$null)
if ($LASTEXITCODE -ne 0) {
    Write-Host "[FAIL] Docker engine is unreachable (exit code $LASTEXITCODE). Start Docker Desktop and retry." -ForegroundColor Red
    exit 1
}

$Results = New-Object System.Collections.ArrayList
$FailedCount = 0

Push-Location $Root
try {
    foreach ($b in $Builds) {
        $dfPath = Join-Path $Root $b.Dockerfile
        Write-Host ""
        Write-Host "=== Building $($b.Name): $($b.Image) ===" -ForegroundColor Cyan

        if (-not (Test-Path $dfPath)) {
            Write-Host "[FAIL] Missing Dockerfile: $($b.Dockerfile)" -ForegroundColor Red
            $FailedCount++
            [void]$Results.Add([PSCustomObject]@{
                Image  = $b.Image
                Status = "FAILED"
                Detail = "Missing Dockerfile: $($b.Dockerfile)"
            })
            continue
        }

        $global:LASTEXITCODE = 0
        & docker build -f $b.Dockerfile -t $b.Image .
        $buildCode = $LASTEXITCODE

        if ($buildCode -ne 0) {
            Write-Host "[FAIL] docker build failed for $($b.Image) with exit code $buildCode." -ForegroundColor Red
            $FailedCount++
            [void]$Results.Add([PSCustomObject]@{
                Image  = $b.Image
                Status = "FAILED"
                Detail = "docker build exited with code $buildCode"
            })
            continue
        }

        $global:LASTEXITCODE = 0
        $inspectOut = & docker image inspect --format "{{.Id}} | {{.Size}} bytes" $b.Image 2>&1
        $inspectCode = $LASTEXITCODE

        if ($inspectCode -ne 0 -or -not $inspectOut) {
            $errText = ($inspectOut | Out-String).Trim()
            Write-Host "[FAIL] Build exited 0 but docker image inspect failed for $($b.Image): $errText" -ForegroundColor Red
            $FailedCount++
            [void]$Results.Add([PSCustomObject]@{
                Image  = $b.Image
                Status = "FAILED"
                Detail = "Image inspect failed (exit code $inspectCode)"
            })
            continue
        }

        Write-Host "[OK] Built and verified $($b.Image) ($inspectOut)" -ForegroundColor Green
        [void]$Results.Add([PSCustomObject]@{
            Image  = $b.Image
            Status = "SUCCESS"
            Detail = ($inspectOut | Out-String).Trim()
        })
    }
}
finally {
    Pop-Location
}

Write-Host ""
Write-Host "=== Standalone Sandbox Build Summary (:$TagSuffix) ===" -ForegroundColor White
foreach ($r in $Results) {
    $color = if ($r.Status -eq "SUCCESS") { "Green" } else { "Red" }
    Write-Host ("  [{0,-7}] {1,-48} {2}" -f $r.Status, $r.Image, $r.Detail) -ForegroundColor $color
}
Write-Host ""

if ($FailedCount -gt 0) {
    Write-Host "RESULT: FAILED ($FailedCount of $($Builds.Count) image(s) failed to build)." -ForegroundColor Red
    exit 1
}

Write-Host "RESULT: SUCCESS (all $($Builds.Count) standalone sandbox images built and verified with tag ':$TagSuffix')." -ForegroundColor Green
exit 0
