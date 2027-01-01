param(
    [Parameter(Mandatory = $true)][string]$RootDir,
    [switch]$SkipWarmup,
    [switch]$NoBrowser,
    [int]$DockerWaitSeconds = 60,
    [int]$OllamaWaitSeconds = 25,
    [int]$ServiceWaitSeconds = 30
)

$ErrorActionPreference = 'Continue'
$sw = [System.Diagnostics.Stopwatch]::StartNew()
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

function Ok($msg)   { Write-Host "[OK]    $msg" -ForegroundColor Green }
function Info($msg) { Write-Host "[INFO]  $msg" -ForegroundColor Cyan }
function Warn($msg) { Write-Host "[WARN]  $msg" -ForegroundColor Yellow }
function Fail($msg) { Write-Host "[FAIL]  $msg" -ForegroundColor Red }

function Test-HttpJson($url, $timeoutSec = 3) {
    try {
        return Invoke-RestMethod -Uri $url -Method Get -TimeoutSec $timeoutSec -ErrorAction Stop
    } catch {
        return $null
    }
}

function Test-PortInUse($port) {
    try {
        $conn = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
        return ($null -ne $conn)
    } catch {
        return $false
    }
}

function Get-PortOwnerPid($port) {
    try {
        $conn = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($conn) { return [int]$conn.OwningProcess }
    } catch {}
    return $null
}

Write-Host ""
Write-Host "=== ResolveQ One-Click Startup ===" -ForegroundColor White
Info "Root: $RootDir"

# 1. Verify Python & Node.js
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    Fail "Python not found on PATH. Install Python 3.11+ before launching ResolveQ."
    exit 1
}
$pyVer = (& python --version 2>&1)
Ok "Python detected: $pyVer"

$nodeCmd = Get-Command node -ErrorAction SilentlyContinue
if (-not $nodeCmd) {
    Fail "Node.js not found on PATH. Install Node.js 20+ before launching ResolveQ."
    exit 1
}
$nodeVer = (& node --version 2>&1)
Ok "Node.js detected: $nodeVer"

# 2. Backend virtual environment
$VenvPy = Join-Path $RootDir 'backend\.venv\Scripts\python.exe'
$BackendRun = Join-Path $RootDir 'backend\run.py'
if (-not (Test-Path $VenvPy)) {
    Fail "Backend virtual environment missing at: $VenvPy"
    Write-Host "       Create it inside ResolveQ\backend with: python -m venv .venv && .\.venv\Scripts\pip install -r requirements.txt"
    exit 1
}
Ok "Backend virtual environment ready"

# 3. Frontend dependencies
$FrontendDir = Join-Path $RootDir 'frontend'
$NodeModules = Join-Path $FrontendDir 'node_modules'
if (-not (Test-Path $NodeModules)) {
    Fail "Frontend node_modules missing at: $NodeModules"
    Write-Host "       Run inside ResolveQ\frontend: npm install"
    exit 1
}
Ok "Frontend dependencies ready"

# 4. Docker Desktop & Engine
$dockerCmd = Get-Command docker -ErrorAction SilentlyContinue
$dockerReady = $false
if (-not $dockerCmd) {
    Warn "Docker CLI not found on PATH. Sandbox execution will be unavailable."
} else {
    $null = (& docker info --format '{{.ServerVersion}}' 2>$null)
    if ($LASTEXITCODE -eq 0) {
        $dockerReady = $true
        Ok "Docker engine ready"
    } else {
        $dockerExe = 'C:\Program Files\Docker\Docker\Docker Desktop.exe'
        if (Test-Path $dockerExe) {
            Info "Starting Docker Desktop (waiting up to ${DockerWaitSeconds}s)..."
            Start-Process -FilePath $dockerExe | Out-Null
            $deadline = (Get-Date).AddSeconds($DockerWaitSeconds)
            while ((Get-Date) -lt $deadline) {
                Start-Sleep -Seconds 3
                $null = (& docker info --format '{{.ServerVersion}}' 2>$null)
                if ($LASTEXITCODE -eq 0) {
                    $dockerReady = $true
                    break
                }
            }
            if ($dockerReady) { Ok "Docker engine ready" } else { Warn "Docker Desktop did not finish starting within ${DockerWaitSeconds}s." }
        } else {
            Warn "Docker Desktop executable not found. Start Docker manually for sandbox execution."
        }
    }
}

# 5. Standalone sandbox image checks
if ($dockerReady) {
    $missingImages = @()
    foreach ($imgName in $SandboxImages) {
        $imgId = (& docker images -q $imgName 2>$null)
        if ($imgId) {
            Ok "Sandbox image available: $imgName"
        } else {
            $missingImages += $imgName
            Warn "Sandbox image '$imgName' missing."
        }
    }
    if ($missingImages.Count -gt 0) {
        Warn "Build missing standalone images from ResolveQ root: .\scripts\build_standalone_sandboxes.ps1 -TagSuffix latest"
    }
}

# 6. Ollama & local model check
$ollamaUp = $false
$tags = Test-HttpJson 'http://127.0.0.1:11434/api/tags' 3
if ($tags) {
    $ollamaUp = $true
    Ok "Ollama ready"
} else {
    $ollamaExe = Get-Command ollama -ErrorAction SilentlyContinue
    if ($ollamaExe) {
        Info "Starting Ollama daemon (waiting up to ${OllamaWaitSeconds}s)..."
        Start-Process -FilePath $ollamaExe.Source -ArgumentList 'serve' -WindowStyle Hidden | Out-Null
        $deadline = (Get-Date).AddSeconds($OllamaWaitSeconds)
        while ((Get-Date) -lt $deadline) {
            Start-Sleep -Seconds 2
            $tags = Test-HttpJson 'http://127.0.0.1:11434/api/tags' 3
            if ($tags) {
                $ollamaUp = $true
                break
            }
        }
        if ($ollamaUp) { Ok "Ollama ready" } else { Warn "Ollama did not respond within ${OllamaWaitSeconds}s. Agents will run deterministic fallback." }
    } else {
        Warn "Ollama not found on PATH. Agents will run deterministic fallback."
    }
}

$modelInstalled = $false
if ($ollamaUp -and $tags.models) {
    $names = @($tags.models | ForEach-Object { $_.name })
    if ($names -contains $ModelName -or ($names | Where-Object { $_ -like 'qwen2.5-coder*' })) {
        $modelInstalled = $true
        Ok "AI model available locally: $ModelName"
    } else {
        Warn "Model '$ModelName' not found locally (available: $($names -join ', ')). Pull manually when online: ollama pull $ModelName"
    }
}

# 7. Optional model warm-up (keeps resident in GPU VRAM for 30m)
if ($ollamaUp -and $modelInstalled -and -not $SkipWarmup) {
    $ps = Test-HttpJson 'http://127.0.0.1:11434/api/ps' 3
    $alreadyHot = $false
    if ($ps -and $ps.models) {
        if ($ps.models | Where-Object { $_.name -like 'qwen2.5-coder*' }) {
            $alreadyHot = $true
        }
    }
    if ($alreadyHot) {
        Ok "AI model already warm in memory"
    } else {
        Info "Warming up $ModelName (keep_alive=30m)..."
        try {
            $body = @{ model = $ModelName; prompt = 'ok'; stream = $false; keep_alive = '30m'; options = @{ num_predict = 1 } } | ConvertTo-Json -Depth 4
            $null = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/generate' -Method Post -ContentType 'application/json' -Body $body -TimeoutSec 45 -ErrorAction Stop
            Ok "AI model warmed and resident"
        } catch {
            Warn "Model warm-up skipped: $($_.Exception.Message)"
        }
    }
}

# 8. Backend port 8001 (reuse if healthy ResolveQ; refuse to kill unrelated process!)
$backendReady = $false
$status = Test-HttpJson "$BackendUrl/api/system/status" 4
if ($status -and $status.service -eq 'resolveq-backend') {
    $backendReady = $true
    Ok "Backend already online and healthy (reusing port $BackendPort)"
} elseif (Test-PortInUse $BackendPort) {
    $ownerPid = Get-PortOwnerPid $BackendPort
    Fail "Port $BackendPort is occupied by another process (PID $ownerPid), NOT resolveq-backend."
    Write-Host "       Stop that process manually or configure a different BACKEND_PORT. ResolveQ will NOT terminate unrelated processes."
    exit 2
} else {
    Info "Starting ResolveQ backend on $BackendUrl..."
    $logDir = Join-Path $RootDir 'logs'
    if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
    $backendDir = Join-Path $RootDir 'backend'
    $outLog = Join-Path $logDir 'backend_stdout.log'
    $errLog = Join-Path $logDir 'backend_stderr.log'
    Start-Process -FilePath $VenvPy -ArgumentList "`"$BackendRun`"" -WorkingDirectory $backendDir -WindowStyle Hidden -RedirectStandardOutput $outLog -RedirectStandardError $errLog | Out-Null
    $deadline = (Get-Date).AddSeconds($ServiceWaitSeconds)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 1
        $status = Test-HttpJson "$BackendUrl/api/system/status" 3
        if ($status -and $status.service -eq 'resolveq-backend') {
            $backendReady = $true
            break
        }
    }
    if ($backendReady) { Ok "Backend online ($BackendUrl)" } else {
        Fail "Backend failed to become ready within ${ServiceWaitSeconds}s. Inspect: $errLog"
        exit 3
    }
}

# 9. Frontend port 3001 (reuse if healthy ResolveQ; refuse to kill unrelated process!)
$frontendReady = $false
try {
    $fResp = Invoke-WebRequest -Uri "$FrontendUrl/" -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
    if ($fResp.StatusCode -eq 200 -and $fResp.Content -match 'ResolveQ') {
        $frontendReady = $true
        Ok "Frontend already online and healthy (reusing port $FrontendPort)"
    }
} catch {}

if (-not $frontendReady) {
    if (Test-PortInUse $FrontendPort) {
        $ownerPid = Get-PortOwnerPid $FrontendPort
        Fail "Port $FrontendPort is occupied by another process (PID $ownerPid), NOT ResolveQ frontend."
        Write-Host "       Stop that process manually. ResolveQ will NOT terminate unrelated processes."
        exit 4
    }
    Info "Starting ResolveQ frontend on $FrontendUrl..."
    $logDir = Join-Path $RootDir 'logs'
    if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
    $outLog = Join-Path $logDir 'frontend_stdout.log'
    $errLog = Join-Path $logDir 'frontend_stderr.log'
    Start-Process -FilePath 'cmd.exe' -ArgumentList "/c npm run dev -- --host 127.0.0.1 --port $FrontendPort" -WorkingDirectory $FrontendDir -WindowStyle Hidden -RedirectStandardOutput $outLog -RedirectStandardError $errLog | Out-Null
    $deadline = (Get-Date).AddSeconds($ServiceWaitSeconds)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 1
        try {
            $fResp = Invoke-WebRequest -Uri "$FrontendUrl/" -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
            if ($fResp.StatusCode -eq 200 -and $fResp.Content -match 'ResolveQ') {
                $frontendReady = $true
                break
            }
        } catch {}
    }
    if ($frontendReady) { Ok "Frontend online ($FrontendUrl)" } else {
        Fail "Frontend failed to become ready within ${ServiceWaitSeconds}s. Inspect: $errLog"
        exit 5
    }
}

$sw.Stop()
Write-Host ""
Write-Host ("[READY] ResolveQ is ready in {0:N1}s -> {1}" -f $sw.Elapsed.TotalSeconds, $FrontendUrl) -ForegroundColor Green
if (-not $NoBrowser) {
    Start-Process $FrontendUrl | Out-Null
}
exit 0
