[CmdletBinding()]
param(
    [switch]$Stop
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$StatePath = Join-Path $ProjectRoot ".bugrepro-services.json"
$LogRoot = Join-Path $ProjectRoot ".bugrepro-logs"

function Test-ListeningPort {
    param([int]$Port)

    try {
        $listeners = @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction Stop)
        if ($listeners.Count -gt 0) { return $true }
    } catch {
        # The TCP probe below also works when Get-NetTCPConnection is unavailable.
    }

    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $connect = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        if (-not $connect.AsyncWaitHandle.WaitOne(300)) { return $false }
        try { $client.EndConnect($connect); return $true } catch { return $false }
    } finally {
        $client.Dispose()
    }
}

function Stop-OwnedProcess {
    param(
        [int]$ProcessId,
        [ValidateSet("backend", "frontend")][string]$Service
    )

    if ($ProcessId -le 0) { return }
    $processInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction SilentlyContinue
    if (-not $processInfo) {
        Write-Host "$Service is already stopped."
        return
    }

    $expectedPython = [IO.Path]::GetFullPath($Python)
    $actualPython = $processInfo.ExecutablePath
    $commandLine = [string]$processInfo.CommandLine
    $isExpectedCommand = if ($Service -eq "backend") {
        $commandLine -match "-m\s+uvicorn\s+app\.main:app"
    } else {
        $commandLine -match "frontend[\\/]dev_server\.py"
    }
    if (-not $actualPython -or
        -not [string]::Equals([IO.Path]::GetFullPath($actualPython), $expectedPython, [StringComparison]::OrdinalIgnoreCase) -or
        -not $isExpectedCommand) {
        Write-Warning "Did not stop PID $ProcessId because it no longer matches BugRepro's $Service command."
        return
    }

    Stop-Process -Id $ProcessId -ErrorAction Stop
    try { Wait-Process -Id $ProcessId -Timeout 8 -ErrorAction Stop } catch {
        Stop-Process -Id $ProcessId -Force -ErrorAction SilentlyContinue
    }
    Write-Host "$Service stopped."
}

function Wait-ForService {
    param(
        [System.Diagnostics.Process]$Process,
        [int]$Port,
        [string]$Service,
        [string]$LogPath
    )

    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        $Process.Refresh()
        if ($Process.HasExited) {
            throw "$Service exited during startup. Check its log: $LogPath"
        }
        if (Test-ListeningPort -Port $Port) { return }
        Start-Sleep -Milliseconds 500
    }
    throw "$Service did not open port $Port within 30 seconds. Check its log: $LogPath"
}

if ($Stop) {
    if (-not (Test-Path -LiteralPath $StatePath -PathType Leaf)) {
        Write-Host "No BugRepro service state file was found; there are no tracked services to stop."
        exit 0
    }
    try {
        $state = Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json
    } catch {
        throw "Could not read $StatePath. Stop the BugRepro processes manually and remove the invalid state file."
    }
    if ($state.root -ne $ProjectRoot) {
        throw "The service state file belongs to a different project path; refusing to stop its processes."
    }
    Stop-OwnedProcess -ProcessId ([int]$state.frontend_pid) -Service frontend
    Stop-OwnedProcess -ProcessId ([int]$state.backend_pid) -Service backend
    Remove-Item -LiteralPath $StatePath -Force -ErrorAction SilentlyContinue
    Write-Host "BugRepro local services stopped."
    exit 0
}

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Python virtual environment not found at .venv. Create it with 'python -m venv .venv', then install requirements."
}

$dependencyOutput = & $Python -c "import fastapi, uvicorn, git, dotenv"
if ($LASTEXITCODE -ne 0) {
    throw "Required Python packages are missing from .venv. Run '.\.venv\Scripts\python.exe -m pip install -r requirements.txt' and try again."
}

if (Test-Path -LiteralPath $StatePath -PathType Leaf) {
    try {
        $oldState = Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json
        $backendRunning = $oldState.backend_pid -and (Get-Process -Id ([int]$oldState.backend_pid) -ErrorAction SilentlyContinue)
        $frontendRunning = $oldState.frontend_pid -and (Get-Process -Id ([int]$oldState.frontend_pid) -ErrorAction SilentlyContinue)
        if ($backendRunning -or $frontendRunning) {
            throw "BugRepro already has a tracked process. Run '.\start.ps1 -Stop' before starting it again."
        }
        Remove-Item -LiteralPath $StatePath -Force
    } catch {
        if ($_.Exception.Message -like "BugRepro already has a tracked process.*") { throw }
        throw "Could not verify the prior service state. Inspect $StatePath before starting another copy."
    }
}

foreach ($port in @(8000, 5173)) {
    if (Test-ListeningPort -Port $port) {
        $service = if ($port -eq 8000) { "FastAPI backend" } else { "frontend server" }
        throw "Port $port is already occupied, so BugRepro's $service was not started. Stop the existing listener or run '.\start.ps1 -Stop' if it belongs to this project."
    }
}

New-Item -ItemType Directory -Path $LogRoot -Force | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$backendLog = Join-Path $LogRoot "backend-$stamp.log"
$backendErrorLog = Join-Path $LogRoot "backend-$stamp-error.log"
$frontendLog = Join-Path $LogRoot "frontend-$stamp.log"
$frontendErrorLog = Join-Path $LogRoot "frontend-$stamp-error.log"
$backendProcess = $null
$frontendProcess = $null

try {
    if (Test-Path -LiteralPath (Join-Path $ProjectRoot ".env") -PathType Leaf) {
        Write-Host "Gemini configuration file found (.env); secret values are not displayed."
    } else {
        Write-Warning "No project-root .env file found. AI requests need GEMINI_API_KEY and GEMINI_MODEL; copy .env.example to .env and fill it in."
    }

    Write-Host "Starting FastAPI backend on http://127.0.0.1:8000 ..."
    $backendProcess = Start-Process -FilePath $Python `
        -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000") `
        -WorkingDirectory $ProjectRoot -RedirectStandardOutput $backendLog `
        -RedirectStandardError $backendErrorLog -WindowStyle Hidden -PassThru
    @{ root = $ProjectRoot; backend_pid = $backendProcess.Id; frontend_pid = 0 } |
        ConvertTo-Json | Set-Content -LiteralPath $StatePath -Encoding utf8
    Wait-ForService -Process $backendProcess -Port 8000 -Service "FastAPI backend" -LogPath "$backendLog and $backendErrorLog"
    Write-Host "FastAPI backend is ready."

    Write-Host "Starting frontend on http://127.0.0.1:5173 ..."
    $frontendProcess = Start-Process -FilePath $Python `
        -ArgumentList @("frontend/dev_server.py") `
        -WorkingDirectory $ProjectRoot -RedirectStandardOutput $frontendLog `
        -RedirectStandardError $frontendErrorLog -WindowStyle Hidden -PassThru
    @{ root = $ProjectRoot; backend_pid = $backendProcess.Id; frontend_pid = $frontendProcess.Id } |
        ConvertTo-Json | Set-Content -LiteralPath $StatePath -Encoding utf8
    Wait-ForService -Process $frontendProcess -Port 5173 -Service "Frontend server" -LogPath "$frontendLog and $frontendErrorLog"

    Write-Host ""
    Write-Host "BugRepro AI is running: http://127.0.0.1:5173" -ForegroundColor Green
    Write-Host "API documentation:       http://127.0.0.1:8000/docs"
    Write-Host "Stop both services with: .\start.ps1 -Stop"
    Write-Host "Logs: $LogRoot"
} catch {
    if ($frontendProcess -and -not $frontendProcess.HasExited) {
        Stop-Process -Id $frontendProcess.Id -Force -ErrorAction SilentlyContinue
    }
    if ($backendProcess -and -not $backendProcess.HasExited) {
        Stop-Process -Id $backendProcess.Id -Force -ErrorAction SilentlyContinue
    }
    Remove-Item -LiteralPath $StatePath -Force -ErrorAction SilentlyContinue
    throw
}
