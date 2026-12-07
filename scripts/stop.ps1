# Stop and remove this project's containers (Windows PowerShell 5.1+ and PowerShell 7).
# Usage: powershell -ExecutionPolicy Bypass -File scripts\stop.ps1
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host "Error: Docker is not installed." -ForegroundColor Red
    exit 1
}
docker compose down
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host "AI Data Analyst stopped. Workspaces are kept in memory only, so they were discarded."
