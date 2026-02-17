$ErrorActionPreference = "Stop"

Write-Host "NuffNetik - Zapusk" -ForegroundColor Cyan
Write-Host "========================`n" -ForegroundColor Cyan

$backendPath = Join-Path $PSScriptRoot "backend"
$frontendPath = Join-Path $PSScriptRoot "frontend"

if (-not (Test-Path $backendPath)) {
    Write-Host "Error: backend folder not found" -ForegroundColor Red
    exit 1
}

if (-not (Test-Path $frontendPath)) {
    Write-Host "Error: frontend folder not found" -ForegroundColor Red
    exit 1
}

Write-Host "Checking dependencies..." -ForegroundColor Yellow

if (-not (Test-Path (Join-Path $frontendPath "node_modules"))) {
    Write-Host "Installing frontend dependencies..." -ForegroundColor Yellow
    Set-Location $frontendPath
    npm install --silent
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Error installing frontend" -ForegroundColor Red
        exit 1
    }
    Set-Location $PSScriptRoot
}

try {
    $null = python -c "import fastapi, uvicorn" 2>$null
    $packagesInstalled = $true
} catch {
    $packagesInstalled = $false
}

if (-not $packagesInstalled) {
    Write-Host "Installing backend dependencies..." -ForegroundColor Yellow
    Set-Location $backendPath
    python -m pip install -q -r requirements.txt 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Error installing backend" -ForegroundColor Red
        exit 1
    }
    Set-Location $PSScriptRoot
}

Write-Host "`nStarting services...`n" -ForegroundColor Green

Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd `"$backendPath`"; python -m uvicorn main:app --host 0.0.0.0 --port 8000"
Start-Sleep -Seconds 3

Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd `"$frontendPath`"; npm start"

Write-Host "Backend:  http://localhost:8000" -ForegroundColor Cyan
Write-Host "Frontend: http://localhost:3000" -ForegroundColor Cyan
Write-Host ""
Write-Host "Services running in separate windows" -ForegroundColor Green
Write-Host "Close PowerShell windows to stop" -ForegroundColor Yellow
Write-Host ""
