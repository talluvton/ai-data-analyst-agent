# Build and start the app with Docker Compose (Windows PowerShell 5.1+ and PowerShell 7).
# Usage: powershell -ExecutionPolicy Bypass -File scripts\start.ps1
Set-Location (Split-Path -Parent $PSScriptRoot)

function Fail([string]$message) {
    Write-Host "Error: $message" -ForegroundColor Red
    exit 1
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Fail "Docker is not installed. Install Docker Desktop: https://docs.docker.com/get-docker/"
}
docker compose version *> $null
if ($LASTEXITCODE -ne 0) { Fail "Docker Compose v2 ('docker compose') is not available. Update Docker Desktop." }
docker info *> $null
if ($LASTEXITCODE -ne 0) { Fail "Docker is not running. Start Docker Desktop and try again." }

if (-not (Test-Path .env -PathType Leaf)) {
    Write-Host "Error: the .env file is missing. Create it from the example and add your Anthropic API key:" -ForegroundColor Red
    Write-Host "  Copy-Item .env.example .env"
    Write-Host "  # then edit .env and set ANTHROPIC_API_KEY"
    exit 1
}

function Test-PortInUse([int]$port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try { $client.Connect("127.0.0.1", $port); return $true } catch { return $false } finally { $client.Dispose() }
}

# Ports must be free unless this project's containers are already running on them.
$running = docker compose ps -q --status running
if (-not $running) {
    foreach ($port in 3001, 8010) {
        if (Test-PortInUse $port) { Fail "Port $port is already in use. Stop the program using it and try again." }
    }
}

Write-Host "Building and starting the containers (the first build can take a few minutes)..."
docker compose up --build -d --wait --wait-timeout 300
if ($LASTEXITCODE -ne 0) {
    docker compose ps
    Fail "Startup failed. See the logs with: docker compose logs"
}

Write-Host ""
Write-Host "AI Data Analyst is running: http://localhost:3001" -ForegroundColor Green
Write-Host "Stop it with: powershell -ExecutionPolicy Bypass -File scripts\stop.ps1"
