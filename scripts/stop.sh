#!/usr/bin/env bash
# Stop and remove this project's containers (macOS and Linux). Usage: bash scripts/stop.sh
set -euo pipefail
cd "$(dirname "$0")/.."

command -v docker >/dev/null 2>&1 || { echo "Error: Docker is not installed." >&2; exit 1; }
docker compose down
echo "AI Data Analyst stopped. Workspaces are kept in memory only, so they were discarded."
