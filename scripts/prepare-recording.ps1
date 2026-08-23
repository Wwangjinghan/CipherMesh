$ErrorActionPreference = "Stop"

$repository = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $repository

python -m src.cli --profile demo-recording reset-recording-demo
if ($LASTEXITCODE -ne 0) { throw "Recording database reset failed." }

python -m src.cli --profile demo-recording doctor
if ($LASTEXITCODE -ne 0) { throw "Recording profile validation failed." }

Write-Host ""
Write-Host "Recording environment is ready. Start two PowerShell windows:"
Write-Host "Backend:  python -m src.cli --profile demo-recording api --host 127.0.0.1 --port 8000"
Write-Host "Frontend: Set-Location frontend; npm run dev -- --host 127.0.0.1 --port 5173"
Write-Host "Open:     http://127.0.0.1:5173/"
