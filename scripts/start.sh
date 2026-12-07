#!/usr/bin/env bash
# Build and start the app with Docker Compose (macOS and Linux). Usage: bash scripts/start.sh
set -euo pipefail
cd "$(dirname "$0")/.."

fail() { echo "Error: $*" >&2; exit 1; }

command -v docker >/dev/null 2>&1 ||
  fail "Docker is not installed. Install Docker Desktop or Docker Engine: https://docs.docker.com/get-docker/"
docker compose version >/dev/null 2>&1 ||
  fail "Docker Compose v2 ('docker compose') is not available. Update Docker or install the Compose plugin."
docker info >/dev/null 2>&1 ||
  fail "Docker is not running. Start Docker Desktop (or the Docker service) and try again."

if [ ! -f .env ]; then
  echo "Error: the .env file is missing. Create it from the example and add your Anthropic API key:" >&2
  echo "  cp .env.example .env" >&2
  echo "  # then edit .env and set ANTHROPIC_API_KEY" >&2
  exit 1
fi

# Ports must be free unless this project's containers are already running on them.
if [ -z "$(docker compose ps -q --status running)" ]; then
  for port in 3001 8010; do
    if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
      fail "Port $port is already in use. Stop the program using it and try again."
    fi
  done
fi

echo "Building and starting the containers (the first build can take a few minutes)..."
if ! docker compose up --build -d --wait --wait-timeout 300; then
  docker compose ps
  fail "Startup failed. See the logs with: docker compose logs"
fi

echo
echo "AI Data Analyst is running: http://localhost:3001"
echo "Stop it with: bash scripts/stop.sh"
