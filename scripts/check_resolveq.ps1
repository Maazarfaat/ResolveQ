param(
    [Parameter(Mandatory = $true)][string]$RootDir
)

$ErrorActionPreference = 'Continue'
$BackendPort = 8001
$FrontendPort = 3001
$BackendUrl = "http://127.0.0.1:$BackendPort"
$FrontendUrl = "http://127.0.0.1:$FrontendPort"
$ModelName = 'qwen2.5-coder:3b'
$SandboxImages = @(
    'resolveq-sandbox-python:latest',
    'resolveq-sandbox-python-browser:latest',
    'resolveq-sandbox-node:latest'
)

$criticalFail = 0
$degraded = 0

function CheckLine($level, $label, $detail) {
    switch ($level) {
        'OK'   { Write-Host ("[OK]    {0,-28} {1}" -f $label, $detail) -ForegroundColor Green }
        'WARN' { Write-Host ("[WARN]  {0,-28} {1}" -f $label, $detail) -ForegroundColor Yellow; $script:degraded++ }
        'FAIL' { Write-Host ("[FAIL]  {0,-28} {1}" -f $label, $detail) -ForegroundColor Red; $script:criticalFail++ }
    }
}

Write-Host ""
Write-Host "=== ResolveQ Read-Only Diagnostic ===" -ForegroundColor White

# Python & Node
$py = Get-Command python -ErrorAction SilentlyContinue
if ($py) { CheckLine 'OK' 'Python' (& python --version 2>&1) } else { CheckLine 'FAIL' 'Python' 'Not found on PATH' }

$nd = Get-Command node -ErrorAction SilentlyContinue
if ($nd) { CheckLine 'OK' 'Node.js' (& node --version 2>&1) } else { CheckLine 'FAIL' 'Node.js' 'Not found on PATH' }

# Venv & node_modules
$VenvPy = Join-Path $RootDir 'backend\.venv\Scripts\python.exe'
if (Test-Path $VenvPy) { CheckLine 'OK' 'Backend venv' 'Present' } else { CheckLine 'FAIL' 'Backend venv' 'Missing' }

$Nm = Join-Path $RootDir 'frontend\node_modules'
if (Test-Path $Nm) { CheckLine 'OK' 'Frontend node_modules' 'Present' } else { CheckLine 'FAIL' 'Frontend node_modules' 'Missing' }

# Disk free space
try {
    $drive = (Get-Item $RootDir).PSDrive.Name
    $di = Get-PSDrive -Name $drive
    $freeGB = [math]::Round($di.Free / 1GB, 1)
    if ($freeGB -ge 5) { CheckLine 'OK' 'Storage free' "$freeGB GB free on ${drive}:" } else { CheckLine 'WARN' 'Storage free' "Low space: $freeGB GB on ${drive}:" }
} catch { CheckLine 'WARN' 'Storage free' 'Could not measure' }

# Docker & Sandbox image & Managed containers
$dockerCmd = Get-Command docker -ErrorAction SilentlyContinue
if ($dockerCmd) {
    $dVer = (& docker info --format '{{.ServerVersion}}' 2>$null)
    if ($LASTEXITCODE -eq 0) {
        CheckLine 'OK' 'Docker engine' "v$dVer"
        foreach ($imgName in $SandboxImages) {
            $img = (& docker images -q $imgName 2>$null)
            if ($img) {
                CheckLine 'OK' 'Sandbox image' $imgName
            } else {
                CheckLine 'FAIL' 'Sandbox image' "Missing $imgName (build via scripts\build_standalone_sandboxes.ps1)"
            }
        }
        $managed = @(& docker ps -a --filter 'label=resolveq.managed=true' -q 2>$null | Where-Object { $_ })
        if ($managed.Count -eq 0) { CheckLine 'OK' 'Managed containers' '0 active/leftover' } else { CheckLine 'WARN' 'Managed containers' "$($managed.Count) present" }
    } else {
        CheckLine 'FAIL' 'Docker engine' 'Unreachable (start Docker Desktop)'
    }
} else {
    CheckLine 'FAIL' 'Docker engine' 'docker CLI not installed'
}

# Ollama & AI Model
try {
    $tags = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 4 -ErrorAction Stop
    CheckLine 'OK' 'Ollama daemon' 'http://127.0.0.1:11434'
    $names = @($tags.models | ForEach-Object { $_.name })
    if ($names -contains $ModelName) {
        $ps = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/ps' -TimeoutSec 3 -ErrorAction SilentlyContinue
        $hot = $false
        if ($ps -and $ps.models) { $hot = [bool]($ps.models | Where-Object { $_.name -eq $ModelName }) }
        CheckLine 'OK' 'AI model' $(if ($hot) { "$ModelName (resident in memory)" } else { "$ModelName (installed, cold)" })
    } else {
        CheckLine 'WARN' 'AI model' "Missing $ModelName (installed: $($names -join ', '))"
    }
} catch {
    CheckLine 'WARN' 'Ollama daemon' 'Offline (fallback mode active)'
}

# Backend API & DB connectivity & Active investigations
try {
    $st = Invoke-RestMethod -Uri "$BackendUrl/api/system/status" -TimeoutSec 5 -ErrorAction Stop
    if ($st.service -eq 'resolveq-backend') {
        CheckLine 'OK' 'Backend API' "$BackendUrl (v$($st.version))"
        CheckLine 'OK' 'Database connectivity' "$($st.metrics.total_investigations) investigation(s) stored"
        $list = Invoke-RestMethod -Uri "$BackendUrl/api/investigations?limit=30" -TimeoutSec 4 -ErrorAction Stop
        $terminal = @('COMPLETED', 'FAILED', 'CANCELLED', 'HUMAN_INTERVENTION_REQUIRED', 'AWAITING_APPROVAL')
        $active = @($list.investigations | Where-Object { $terminal -notcontains $_.status })
        CheckLine 'OK' 'Active investigations' "$($active.Count) running ($($st.metrics.awaiting_approval) awaiting approval)"
    } else {
        CheckLine 'FAIL' 'Backend API' "Unexpected service on port $BackendPort"
    }
} catch {
    CheckLine 'FAIL' 'Backend API' "Unreachable at $BackendUrl"
}

# Frontend
try {
    $fr = Invoke-WebRequest -Uri "$FrontendUrl/" -UseBasicParsing -TimeoutSec 4 -ErrorAction Stop
    if ($fr.StatusCode -eq 200 -and $fr.Content -match 'ResolveQ') {
        CheckLine 'OK' 'Frontend UI' "$FrontendUrl (HTTP 200)"
    } else {
        CheckLine 'FAIL' 'Frontend UI' "Unexpected response on port $FrontendPort"
    }
} catch {
    CheckLine 'FAIL' 'Frontend UI' "Unreachable at $FrontendUrl"
}

# Database file check
$dbPath = Join-Path $RootDir 'resolveq.db'
if (Test-Path $dbPath) {
    $kb = [math]::Round((Get-Item $dbPath).Length / 1KB, 1)
    CheckLine 'OK' 'Database file' "resolveq.db ($kb KB)"
} else {
    CheckLine 'WARN' 'Database file' 'resolveq.db not yet created'
}

Write-Host ""
if ($criticalFail -gt 0) {
    Write-Host "RESULT: NOT READY ($criticalFail critical issue(s), $degraded warning(s))" -ForegroundColor Red
    exit 2
} elseif ($degraded -gt 0) {
    Write-Host "RESULT: DEGRADED ($degraded warning(s))" -ForegroundColor Yellow
    exit 1
} else {
    Write-Host "RESULT: READY" -ForegroundColor Green
    exit 0
}
