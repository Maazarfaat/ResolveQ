<#
.SYNOPSIS
Safely promotes validated ResolveQ standalone sandbox images to :latest.
Compatible with Windows PowerShell 5.1. Explicitly checks $LASTEXITCODE after
every docker command. Never deletes existing images!

Steps performed:
1. Verify all 3 source :<SourceTag> images exist and inspect their image IDs.
2. Optionally run scripts/test_standalone_sandboxes.ps1 -TagSuffix <SourceTag>.
3. Record existing :latest image IDs to backups/docker_image_manifest_<timestamp>.json.
4. Create recoverable backup tags (<image>:backup-<timestamp>) for any existing :latest images.
5. Re-tag validated :<SourceTag> images as :latest and verify via docker image inspect.
6. Print exact rollback commands.
#>
param(
    [string]$SourceTag = "standalone-test",
    [switch]$SkipSmokeTests
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Continue"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$BackupDir = Join-Path $Root "backups"
$ManifestPath = Join-Path $BackupDir "docker_image_manifest_$Timestamp.json"
$SmokeScript = Join-Path $PSScriptRoot "test_standalone_sandboxes.ps1"

$Repos = @(
    "resolveq-sandbox-python",
    "resolveq-sandbox-python-browser",
    "resolveq-sandbox-node"
)

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host "[FAIL] docker CLI not found on PATH." -ForegroundColor Red
    exit 1
}

$global:LASTEXITCODE = 0
$null = (& docker info --format "{{.ServerVersion}}" 2>$null)
if ($LASTEXITCODE -ne 0) {
    Write-Host "[FAIL] Docker engine is unreachable (exit code $LASTEXITCODE). Start Docker Desktop and retry." -ForegroundColor Red
    exit 1
}

# 1. Verify all source images exist and capture their IDs
Write-Host ""
Write-Host "=== Step 1: Verifying source images (:$SourceTag) ===" -ForegroundColor Cyan
$SourceIds = @{}
foreach ($repo in $Repos) {
    $src = "${repo}:${SourceTag}"
    $global:LASTEXITCODE = 0
    $sid = (& docker image inspect --format "{{.Id}}" $src 2>$null)
    if ($LASTEXITCODE -ne 0 -or -not $sid) {
        Write-Host "[FAIL] Missing validated source image: $src" -ForegroundColor Red
        Write-Host "       Build first with: .\scripts\build_standalone_sandboxes.ps1 -TagSuffix $SourceTag" -ForegroundColor Yellow
        exit 1
    }
    $sidText = ($sid | Out-String).Trim()
    $SourceIds[$repo] = $sidText
    Write-Host "  [OK] $src -> $sidText" -ForegroundColor Green
}

# 2. Run smoke tests unless explicitly skipped
if (-not $SkipSmokeTests) {
    if (-not (Test-Path $SmokeScript)) {
        Write-Host "[FAIL] Smoke test script missing: $SmokeScript" -ForegroundColor Red
        exit 1
    }
    Write-Host ""
    Write-Host "=== Step 2: Running smoke tests on :$SourceTag ===" -ForegroundColor Cyan
    $global:LASTEXITCODE = 0
    & $SmokeScript -TagSuffix $SourceTag
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[FAIL] Smoke tests failed for :$SourceTag (exit code $LASTEXITCODE). Promotion aborted; :latest images were NOT modified." -ForegroundColor Red
        exit 1
    }
} else {
    Write-Host ""
    Write-Host "[WARN] Smoke tests skipped by -SkipSmokeTests." -ForegroundColor Yellow
}

# 3. Capture current :latest image IDs and tag recoverable backups
Write-Host ""
Write-Host "=== Step 3: Recording current :latest IDs and creating backup tags ===" -ForegroundColor Cyan
if (-not (Test-Path $BackupDir)) {
    New-Item -ItemType Directory -Path $BackupDir | Out-Null
}

$ManifestEntries = New-Object System.Collections.ArrayList
$RollbackCommands = New-Object System.Collections.ArrayList

foreach ($repo in $Repos) {
    $latest = "${repo}:latest"
    $backupTag = "${repo}:backup-$Timestamp"
    $global:LASTEXITCODE = 0
    $oldId = (& docker image inspect --format "{{.Id}}" $latest 2>$null)
    if ($LASTEXITCODE -eq 0 -and $oldId) {
        $oldIdText = ($oldId | Out-String).Trim()
        $global:LASTEXITCODE = 0
        & docker tag $latest $backupTag
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[FAIL] Failed to create backup tag $backupTag (exit code $LASTEXITCODE). Aborting before changing :latest." -ForegroundColor Red
            exit 1
        }
        Write-Host "  [OK] Backed up $latest ($oldIdText) -> $backupTag" -ForegroundColor Green
        [void]$ManifestEntries.Add([PSCustomObject]@{
            repository          = $repo
            previous_latest_id  = $oldIdText
            backup_tag          = $backupTag
            promoted_source_tag = "${repo}:${SourceTag}"
            promoted_id         = $SourceIds[$repo]
        })
        [void]$RollbackCommands.Add("docker tag $backupTag $latest")
    } else {
        Write-Host "  [INFO] No pre-existing $latest found; nothing to back up." -ForegroundColor Gray
        [void]$ManifestEntries.Add([PSCustomObject]@{
            repository          = $repo
            previous_latest_id  = $null
            backup_tag          = $null
            promoted_source_tag = "${repo}:${SourceTag}"
            promoted_id         = $SourceIds[$repo]
        })
    }
}

$ManifestObj = [PSCustomObject]@{
    timestamp   = $Timestamp
    source_tag  = $SourceTag
    images      = $ManifestEntries
    rollback    = $RollbackCommands
}
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($ManifestPath, ($ManifestObj | ConvertTo-Json -Depth 6), $utf8NoBom)
Write-Host "  [OK] Wrote manifest: $ManifestPath" -ForegroundColor Green

# 4. Promote validated images to :latest and verify IDs match
Write-Host ""
Write-Host "=== Step 4: Promoting :$SourceTag -> :latest ===" -ForegroundColor Cyan
foreach ($repo in $Repos) {
    $src = "${repo}:${SourceTag}"
    $latest = "${repo}:latest"
    $global:LASTEXITCODE = 0
    & docker tag $src $latest
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[FAIL] Failed to tag $src as $latest (exit code $LASTEXITCODE)." -ForegroundColor Red
        exit 1
    }
    $global:LASTEXITCODE = 0
    $newId = (& docker image inspect --format "{{.Id}}" $latest 2>$null)
    $newIdText = ($newId | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $newIdText -ne $SourceIds[$repo]) {
        Write-Host "[FAIL] Verification failed for $latest (expected $($SourceIds[$repo]), got $newIdText)." -ForegroundColor Red
        exit 1
    }
    Write-Host "  [OK] Promoted $latest -> $newIdText" -ForegroundColor Green
}

Write-Host ""
Write-Host "RESULT: SUCCESS (all 3 standalone images promoted to :latest; prior images preserved)." -ForegroundColor Green
if ($RollbackCommands.Count -gt 0) {
    Write-Host ""
    Write-Host "Rollback commands (restores previous :latest tags without deleting standalone images):" -ForegroundColor Yellow
    foreach ($cmd in $RollbackCommands) {
        Write-Host "  $cmd" -ForegroundColor Yellow
    }
}
Write-Host ""
exit 0
