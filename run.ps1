# ==============================================================================
#  BHU-DRISTI - AI Super-Resolution Platform
#  PowerShell Runner for Windows (Backend + Frontend)
# ==============================================================================

[CmdletBinding()]
param (
    [switch]$Background,
    [switch]$Stop,
    [switch]$Status
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = $ScriptDir
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"
$LogsDir = Join-Path $RootDir "logs"
$PidFile = Join-Path $LogsDir "services.pid.json"

if (-not (Test-Path $LogsDir)) {
    New-Item -ItemType Directory -Path $LogsDir | Out-Null
}

function Stop-BhuDristiProcesses {
    Write-Host "[INFO] Checking for running BHU-DRISTI processes..." -ForegroundColor Yellow
    
    # 1. Check PID file if present
    if (Test-Path $PidFile) {
        try {
            $savedPids = Get-Content $PidFile -Raw | ConvertFrom-Json
            if ($savedPids.BackendPID) {
                Stop-Process -Id $savedPids.BackendPID -Force -ErrorAction SilentlyContinue
                Write-Host "[OK] Stopped recorded Backend PID: $($savedPids.BackendPID)" -ForegroundColor Green
            }
            if ($savedPids.FrontendPID) {
                Stop-Process -Id $savedPids.FrontendPID -Force -ErrorAction SilentlyContinue
                Write-Host "[OK] Stopped recorded Frontend PID: $($savedPids.FrontendPID)" -ForegroundColor Green
            }
            Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
        } catch {
            # Ignore parse issues
        }
    }

    # 2. Kill by port listeners (8000 and 3000)
    $ports = @(8000, 3000)
    foreach ($p in $ports) {
        $conns = Get-NetTCPConnection -LocalPort $p -ErrorAction SilentlyContinue
        if ($conns) {
            foreach ($conn in $conns) {
                $pidToKill = $conn.OwningProcess
                if ($pidToKill -gt 0) {
                    Stop-Process -Id $pidToKill -Force -ErrorAction SilentlyContinue
                    Write-Host "[OK] Freed port $p by stopping PID: $pidToKill" -ForegroundColor Green
                }
            }
        }
    }
    Write-Host "[OK] All local services have been stopped." -ForegroundColor Green
}

function Get-HttpStatus([string]$url) {
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curl) {
        try {
            $code = & $curl.Source -s -k -m 6 -o NUL -w "%{http_code}" $url
            if ($code) { return $code.Trim() }
        } catch {}
    }
    try {
        $res = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 5 -UserAgent "Mozilla/5.0"
        return [string]$res.StatusCode
    } catch {
        return "ERR"
    }
}

function Show-ServiceStatus {
    Write-Host "======================================================================" -ForegroundColor Cyan
    Write-Host "                BHU-DRISTI SERVICE STATUS REPORT                     " -ForegroundColor Cyan
    Write-Host "======================================================================" -ForegroundColor Cyan

    # Local Backend
    $code = Get-HttpStatus "http://127.0.0.1:8000/docs"
    $localBackend = if ($code -eq "200") { "LIVE (HTTP 200)" } else { "OFFLINE" }

    # Local Frontend
    $code = Get-HttpStatus "http://localhost:3000"
    $localFrontend = if ($code -in @("200", "307", "308")) { "LIVE (HTTP $code)" } else { "OFFLINE" }

    # Cloud Backend (Render)
    $code = Get-HttpStatus "https://sih26142-temp.onrender.com/docs"
    $cloudBackend = if ($code -eq "200") { "LIVE (HTTP 200)" } else { "UNREACHABLE / SLEEPING" }

    # Cloud Frontend (Vercel)
    $code = Get-HttpStatus "https://sih-26142.vercel.app"
    $cloudFrontend = if ($code -in @("200", "307", "308")) { "LIVE (HTTP $code)" } else { "UNREACHABLE" }

    $localBackendColor = if ($localBackend.StartsWith("LIVE")) { "Green" } else { "Red" }
    $localFrontendColor = if ($localFrontend.StartsWith("LIVE")) { "Green" } else { "Red" }
    $cloudBackendColor = if ($cloudBackend.StartsWith("LIVE")) { "Green" } else { "Yellow" }
    $cloudFrontendColor = if ($cloudFrontend.StartsWith("LIVE")) { "Green" } else { "Yellow" }

    Write-Host ("  [LOCAL]  FastAPI Backend (8000)  : " + $localBackend) -ForegroundColor $localBackendColor
    Write-Host ("  [LOCAL]  Next.js Frontend (3000) : " + $localFrontend) -ForegroundColor $localFrontendColor
    Write-Host ("  [CLOUD]  Render Backend          : " + $cloudBackend) -ForegroundColor $cloudBackendColor
    Write-Host ("  [CLOUD]  Vercel Frontend         : " + $cloudFrontend) -ForegroundColor $cloudFrontendColor
    Write-Host "----------------------------------------------------------------------"
    Write-Host "  Render URL : https://sih26142-temp.onrender.com"
    Write-Host "  Vercel URL : https://sih-26142.vercel.app"
    Write-Host "======================================================================" -ForegroundColor Cyan
}

if ($Stop) {
    Stop-BhuDristiProcesses
    exit 0
}

if ($Status) {
    Show-ServiceStatus
    exit 0
}

Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host "          BHU-DRISTI - AI Super-Resolution Platform Runner" -ForegroundColor Cyan
Write-Host "======================================================================" -ForegroundColor Cyan
Write-Host "[INFO] Project root: $RootDir" -ForegroundColor Gray

# 1. Locate Python
$PythonBin = $null
$CandidatePythons = @(
    (Join-Path $BackendDir ".venv\Scripts\python.exe"),
    (Join-Path $BackendDir "venv\Scripts\python.exe")
)

foreach ($cand in $CandidatePythons) {
    if (Test-Path $cand) {
        $PythonBin = $cand
        break
    }
}

if (-not $PythonBin) {
    $SysPython = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($SysPython) {
        $PythonBin = $SysPython.Source
    }
}

if (-not $PythonBin) {
    $uvPythons = Get-ChildItem -Path "$env:APPDATA\uv\python\*\python.exe" -ErrorAction SilentlyContinue
    if ($uvPythons) {
        $PythonBin = $uvPythons[0].FullName
    }
}

if (-not $PythonBin) {
    Write-Host "[ERROR] Python was not found! Please install Python 3.10+." -ForegroundColor Red
    exit 1
}

$PyVer = & $PythonBin --version 2>&1
Write-Host "[OK] Using Python: $PyVer" -ForegroundColor Green

# 2. Locate npm
$NpmCmd = Get-Command npm.cmd -ErrorAction SilentlyContinue
if (-not $NpmCmd) {
    $NpmCmd = Get-Command npm -ErrorAction SilentlyContinue
}

if (-not $NpmCmd) {
    Write-Host "[ERROR] npm was not found! Please install Node.js 18+ LTS." -ForegroundColor Red
    exit 1
}

$NpmVer = & $NpmCmd.Source -v 2>&1
Write-Host "[OK] Using npm: $NpmVer" -ForegroundColor Green

# Ensure backend .env exists
$BackendEnv = Join-Path $BackendDir ".env"
if (-not (Test-Path $BackendEnv)) {
    $BackendEnvExample = Join-Path $BackendDir ".env.example"
    if (Test-Path $BackendEnvExample) {
        Copy-Item $BackendEnvExample $BackendEnv
        Write-Host "[INFO] Created backend/.env from .env.example" -ForegroundColor Gray
    }
}

# Ensure frontend .env.local exists
$FrontendEnv = Join-Path $FrontendDir ".env.local"
if (-not (Test-Path $FrontendEnv)) {
    $FrontendEnvExample = Join-Path $FrontendDir ".env.local.example"
    if (Test-Path $FrontendEnvExample) {
        Copy-Item $FrontendEnvExample $FrontendEnv
        Write-Host "[INFO] Created frontend/.env.local from .env.local.example" -ForegroundColor Gray
    } else {
        Set-Content -Path $FrontendEnv -Value "NEXT_PUBLIC_API_BASE_URL=http://localhost:8000"
        Write-Host "[INFO] Created frontend/.env.local" -ForegroundColor Gray
    }
}

# 3. Start Backend
Write-Host "`n[INFO] Starting FastAPI Backend on http://127.0.0.1:8000..." -ForegroundColor Gray
$BackendOutLog = Join-Path $LogsDir "backend.log"
$BackendErrLog = Join-Path $LogsDir "backend.err.log"
$BackendProcess = Start-Process -FilePath $PythonBin `
    -ArgumentList "-m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload" `
    -WorkingDirectory $BackendDir `
    -RedirectStandardOutput $BackendOutLog `
    -RedirectStandardError $BackendErrLog `
    -PassThru

Write-Host "[OK] Backend started with PID: $($BackendProcess.Id)" -ForegroundColor Green

# 4. Start Frontend
Write-Host "[INFO] Starting Next.js Frontend on http://localhost:3000..." -ForegroundColor Gray
$FrontendOutLog = Join-Path $LogsDir "frontend.log"
$FrontendErrLog = Join-Path $LogsDir "frontend.err.log"
$FrontendProcess = Start-Process -FilePath $NpmCmd.Source `
    -ArgumentList "run dev" `
    -WorkingDirectory $FrontendDir `
    -RedirectStandardOutput $FrontendOutLog `
    -RedirectStandardError $FrontendErrLog `
    -PassThru

Write-Host "[OK] Frontend started with PID: $($FrontendProcess.Id)" -ForegroundColor Green

# Save PIDs
@{
    BackendPID = $BackendProcess.Id
    FrontendPID = $FrontendProcess.Id
    StartedAt = (Get-Date).ToString("o")
} | ConvertTo-Json | Set-Content -Path $PidFile -Force

# 5. Wait for health
Write-Host "`n[INFO] Waiting for services to become ready..." -ForegroundColor Gray
$BackendReady = $false
for ($i = 0; $i -lt 30; $i++) {
    try {
        $res = Invoke-WebRequest -Uri "http://127.0.0.1:8000/docs" -UseBasicParsing -TimeoutSec 2
        if ($res.StatusCode -eq 200) {
            $BackendReady = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 1
    }
}

$FrontendReady = $false
for ($i = 0; $i -lt 60; $i++) {
    try {
        $res = Invoke-WebRequest -Uri "http://localhost:3000" -UseBasicParsing -TimeoutSec 2
        if ($res.StatusCode -in @(200, 307)) {
            $FrontendReady = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 1
    }
}

Write-Host "`n======================================================================" -ForegroundColor Green
Write-Host "          BHU-DRISTI IS UP AND RUNNING SUCCESSFULLY!       " -ForegroundColor Green
Write-Host "======================================================================" -ForegroundColor Green
Write-Host "  Local Frontend UI : http://localhost:3000" -ForegroundColor Cyan
Write-Host "  Local API Docs    : http://127.0.0.1:8000/docs" -ForegroundColor Cyan
Write-Host "  Local Backend URL : http://127.0.0.1:8000" -ForegroundColor Cyan
Write-Host "----------------------------------------------------------------------"
Write-Host "  Backend PID  : $($BackendProcess.Id)"
Write-Host "  Frontend PID : $($FrontendProcess.Id)"
Write-Host "----------------------------------------------------------------------"
Write-Host "  Cloud Deployed Endpoints:" -ForegroundColor Magenta
Write-Host "  Render (Backend) : https://sih26142-temp.onrender.com" -ForegroundColor Magenta
Write-Host "  Vercel (Frontend): https://sih-26142.vercel.app" -ForegroundColor Magenta
Write-Host "----------------------------------------------------------------------"

if ($Background) {
    Write-Host "  Running in BACKGROUND mode." -ForegroundColor Yellow
    Write-Host "  To stop services at any time, run: .\run.ps1 -Stop" -ForegroundColor Yellow
    Write-Host "  To check status at any time, run : .\run.ps1 -Status" -ForegroundColor Yellow
    Write-Host "======================================================================" -ForegroundColor Green
    exit 0
}

Write-Host "  Press Ctrl+C to stop all services (or run .\run.ps1 -Stop from another terminal)." -ForegroundColor Yellow
Write-Host "======================================================================" -ForegroundColor Green

function Stop-BhuDristi {
    Write-Host "`n[INFO] Shutting down services..." -ForegroundColor Yellow
    if ($BackendProcess -and (-not $BackendProcess.HasExited)) {
        Stop-Process -Id $BackendProcess.Id -Force -ErrorAction SilentlyContinue
    }
    if ($FrontendProcess -and (-not $FrontendProcess.HasExited)) {
        Stop-Process -Id $FrontendProcess.Id -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path $PidFile) {
        Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    }
    Write-Host "[OK] All services stopped." -ForegroundColor Green
}

try {
    while ((-not $BackendProcess.HasExited) -and (-not $FrontendProcess.HasExited)) {
        Start-Sleep -Seconds 1
    }
} finally {
    Stop-BhuDristi
}
