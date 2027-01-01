<#
.SYNOPSIS
Non-destructive smoke tests for ResolveQ standalone sandbox Docker images.
Compatible with Windows PowerShell 5.1. Validates each image under the intended
non-root runtime user and hardened container restrictions (--cap-drop=ALL,
--security-opt no-new-privileges, --network=none, automatic --rm cleanup).
Never enables privileged mode, never modifies or removes existing images.
#>
param(
    [string]$TagSuffix = "standalone-test"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Continue"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$SeccompSrc = Join-Path $Root "sandbox\seccomp-browser.json"
$TempSeccomp = $null

$PythonImage  = "resolveq-sandbox-python:$TagSuffix"
$PyBrwImage   = "resolveq-sandbox-python-browser:$TagSuffix"
$NodeBrwImage = "resolveq-sandbox-node:$TagSuffix"

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host "[FAIL] docker CLI not found on PATH." -ForegroundColor Red
    exit 1
}

$null = (& docker info --format "{{.ServerVersion}}" 2>$null)
if ($LASTEXITCODE -ne 0) {
    Write-Host "[FAIL] Docker engine is unreachable (exit code $LASTEXITCODE). Start Docker Desktop and retry." -ForegroundColor Red
    exit 1
}

# Build temp seccomp profile matching SandboxManager.create() for Chromium under cap_drop=ALL
if (Test-Path $SeccompSrc) {
    try {
        $raw = Get-Content -Path $SeccompSrc -Raw -Encoding UTF8
        $profile = $raw | ConvertFrom-Json
        $extra1 = [PSCustomObject]@{ names = @("clone3"); action = "SCMP_ACT_ERRNO"; errnoRet = 38 }
        $extra2 = [PSCustomObject]@{ names = @("chroot"); action = "SCMP_ACT_ALLOW" }
        $syscalls = New-Object System.Collections.ArrayList
        foreach ($s in $profile.syscalls) { [void]$syscalls.Add($s) }
        [void]$syscalls.Add($extra1)
        [void]$syscalls.Add($extra2)
        $profile.syscalls = $syscalls.ToArray()
        $TempSeccomp = Join-Path $env:TEMP ("resolveq-seccomp-smoke-" + [guid]::NewGuid().ToString("N").Substring(0, 8) + ".json")
        # Write UTF-8 without BOM so Docker daemon parses cleanly
        $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::WriteAllText($TempSeccomp, ($profile | ConvertTo-Json -Depth 20 -Compress), $utf8NoBom)
    } catch {
        Write-Host "[WARN] Could not prepare seccomp profile copy ($($_.Exception.Message)); falling back to default Docker seccomp." -ForegroundColor Yellow
        $TempSeccomp = $null
    }
}

$Results = New-Object System.Collections.ArrayList
$FailedCount = 0

function Add-TestResult([string]$Name, [string]$Status, [string]$Detail) {
    [void]$script:Results.Add([PSCustomObject]@{
        Test   = $Name
        Status = $Status
        Detail = $Detail
    })
    $color = if ($Status -eq "PASS") { "Green" } else { "Red" }
    Write-Host ("  [{0,-4}] {1} -- {2}" -f $Status, $Name, $Detail) -ForegroundColor $color
    if ($Status -ne "PASS") { $script:FailedCount++ }
}

function Test-ImagePresent([string]$Image) {
    $global:LASTEXITCODE = 0
    $null = (& docker image inspect $Image 2>$null)
    return ($LASTEXITCODE -eq 0)
}

# Shared Python script run INSIDE browser sandboxes as non-root user 10002:10002.
# Serves a tiny HTML page on 127.0.0.1 ephemeral port, launches Chromium headless,
# renders the page, captures a PNG screenshot, validates PNG magic header & size,
# and verifies resolveq_browser imports cleanly.
$BrowserSmokePy = @'
import http.server, socketserver, threading, tempfile, pathlib, json
import resolveq_browser
from playwright.sync_api import sync_playwright

class QuietHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<!doctype html><html><head><title>ResolveQ Smoke</title></head><body><h1>ResolveQ OK</h1><p id='status'>rendered</p></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, format, *args):
        pass

with socketserver.TCPServer(("127.0.0.1", 0), QuietHandler) as httpd:
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        with tempfile.TemporaryDirectory() as td:
            shot = pathlib.Path(td) / "smoke.png"
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    chromium_sandbox=True,
                    args=[
                        "--disable-dev-shm-usage",
                        "--disable-gpu",
                        "--disable-background-networking",
                        "--disable-component-update",
                        "--disable-sync",
                    ],
                )
                page = browser.new_page(viewport={"width": 800, "height": 600})
                page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded", timeout=15000)
                text = page.locator("#status").inner_text(timeout=5000)
                assert text.strip() == "rendered", f"Unexpected text: {text!r}"
                page.screenshot(path=str(shot), full_page=False, timeout=10000)
                browser.close()
            raw = shot.read_bytes()
            assert raw.startswith(b"\x89PNG\r\n\x1a\n"), "Captured file is not a valid PNG"
            assert len(raw) > 500, f"Screenshot unexpectedly small: {len(raw)} bytes"
            print(json.dumps({"ok": True, "png_bytes": len(raw), "resolveq_browser": True}))
    finally:
        httpd.shutdown()
'@
$BrowserSmokeB64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($BrowserSmokePy))

function Invoke-BrowserSmoke([string]$Label, [string]$Image, [string[]]$PreCheckArgs = @()) {
    if (-not (Test-ImagePresent $Image)) {
        Add-TestResult $Label "FAIL" "Image missing: $Image"
        return
    }
    $commonArgs = @(
        "run", "--rm",
        "--cap-drop=ALL",
        "--security-opt", "no-new-privileges",
        "--network=none",
        "--shm-size=256m",
        "--memory=1536m",
        "--pids-limit=512"
    )
    if ($TempSeccomp) {
        $commonArgs += @("--security-opt", "seccomp=$TempSeccomp")
    }

    if ($PreCheckArgs.Count -gt 0) {
        $global:LASTEXITCODE = 0
        $preOut = & docker @commonArgs --user "10001:10001" -e "HOME=/home/resolveq" $Image @PreCheckArgs 2>&1
        $preCode = $LASTEXITCODE
        if ($preCode -ne 0) {
            Add-TestResult "$Label (runtime)" "FAIL" "Exit $preCode -- $(($preOut | Out-String).Trim())"
            return
        }
        Add-TestResult "$Label (runtime)" "PASS" (($preOut | Out-String).Trim())
    }

    # Invoke venv python directly without nested sh -c double quotes (Windows PowerShell 5.1 safe)
    $pyExpr = "import base64; exec(base64.b64decode('$BrowserSmokeB64').decode())"
    $global:LASTEXITCODE = 0
    $brwOut = & docker @commonArgs --user "10002:10002" -e "HOME=/home/browser" -e "PYTHONNOUSERSITE=1" -e "PLAYWRIGHT_BROWSERS_PATH=/opt/resolveq/browsers" $Image /opt/resolveq/venv/bin/python -I -c $pyExpr 2>&1
    $brwCode = $LASTEXITCODE
    if ($brwCode -ne 0) {
        Add-TestResult "$Label (chromium)" "FAIL" "Exit $brwCode -- $(($brwOut | Out-String).Trim())"
        return
    }
    Add-TestResult "$Label (chromium)" "PASS" (($brwOut | Out-String).Trim())
}

try {
    Write-Host ""
    Write-Host "=== ResolveQ Standalone Sandbox Smoke Tests (:$TagSuffix) ===" -ForegroundColor White

    # 1. Python Sandbox (user 10001:10001)
    Write-Host ""
    Write-Host "--- 1. $PythonImage ---" -ForegroundColor Cyan
    if (-not (Test-ImagePresent $PythonImage)) {
        Add-TestResult "Python sandbox" "FAIL" "Image missing: $PythonImage"
    } else {
        $pyExprMain = "import sys, fastapi, uvicorn, pydantic, httpx, pytest; print('python=' + sys.version.split()[0] + ' fastapi=' + fastapi.__version__)"
        $global:LASTEXITCODE = 0
        $out = & docker run --rm --cap-drop=ALL --security-opt no-new-privileges --network=none --memory=1g --pids-limit=256 --user "10001:10001" -e "HOME=/home/resolveq" $PythonImage python -c $pyExprMain 2>&1
        $code = $LASTEXITCODE
        if ($code -ne 0) {
            Add-TestResult "Python sandbox" "FAIL" "Exit $code -- $(($out | Out-String).Trim())"
        } else {
            Add-TestResult "Python sandbox" "PASS" (($out | Out-String).Trim())
        }
    }

    # 2. Python + Browser Sandbox (10001 app deps + 10002 Playwright/Chromium screenshot)
    Write-Host ""
    Write-Host "--- 2. $PyBrwImage ---" -ForegroundColor Cyan
    Invoke-BrowserSmoke "Python-Browser" $PyBrwImage @("python", "-c", "import fastapi, uvicorn, pydantic, httpx, pytest; print('app_deps=ok')")

    # 3. Node.js + Browser Sandbox (10001 Node.js + 10002 Playwright/Chromium screenshot)
    Write-Host ""
    Write-Host "--- 3. $NodeBrwImage ---" -ForegroundColor Cyan
    Invoke-BrowserSmoke "Node-Browser" $NodeBrwImage @("node", "--version")
}
finally {
    if ($TempSeccomp -and (Test-Path $TempSeccomp)) {
        Remove-Item -Path $TempSeccomp -Force -ErrorAction SilentlyContinue
    }
}

Write-Host ""
Write-Host "=== Smoke Test Summary (:$TagSuffix) ===" -ForegroundColor White
$PassedCount = @($Results | Where-Object { $_.Status -eq "PASS" }).Count
Write-Host "Passed: $PassedCount / $($Results.Count) | Failed: $FailedCount" -ForegroundColor $(if ($FailedCount -eq 0) { "Green" } else { "Red" })
Write-Host ""

if ($FailedCount -gt 0) {
    Write-Host "RESULT: FAILED ($FailedCount smoke test(s) failed)." -ForegroundColor Red
    exit 1
}

Write-Host "RESULT: SUCCESS (all standalone sandbox smoke tests passed under non-root hardened isolation)." -ForegroundColor Green
exit 0
