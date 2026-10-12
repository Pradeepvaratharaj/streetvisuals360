$ErrorActionPreference = 'Stop'

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$backendPath = Join-Path $projectRoot 'backend'
$frontendPath = Join-Path $projectRoot 'frontend'
$inferenceBackendPython = Join-Path $projectRoot 'backend-ai-venv\Scripts\python.exe'
$standardBackendPython = Join-Path $backendPath 'venv\Scripts\python.exe'
$backendPython = if (Test-Path -LiteralPath $inferenceBackendPython -PathType Leaf) {
    $inferenceBackendPython
} else {
    $standardBackendPython
}

if (-not (Test-Path -LiteralPath $backendPath -PathType Container)) {
    throw "Backend folder not found: $backendPath"
}

if (-not (Test-Path -LiteralPath $frontendPath -PathType Container)) {
    throw "Frontend folder not found: $frontendPath"
}

if (-not (Test-Path -LiteralPath $backendPython -PathType Leaf)) {
    throw "Backend virtual-environment Python not found: $backendPython"
}

Write-Host 'Starting Street Visuals 360 development servers...' -ForegroundColor Cyan
Write-Host 'Backend:  http://127.0.0.1:8000'
Write-Host 'Frontend: http://localhost:5173'

$backendCommand = "Set-Location -LiteralPath '$backendPath'; & '$backendPython' -m uvicorn main:app --reload"
$frontendCommand = "Set-Location -LiteralPath '$frontendPath'; npm run dev"

Start-Process powershell.exe -ArgumentList '-NoExit', '-Command', $backendCommand
Start-Process powershell.exe -ArgumentList '-NoExit', '-Command', $frontendCommand

Write-Host 'Backend and frontend terminals opened.' -ForegroundColor Green
