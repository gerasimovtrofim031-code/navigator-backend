#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

OSRM_DIR="$HOME/osrm-data"
OSRM_FILE="/data/south-fed-district-latest.osrm"

echo "[1/3] Checking Docker and OSRM..."
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  if ! docker start osrm-sochi >/dev/null 2>&1; then
    if [ -d "$OSRM_DIR" ]; then
      docker run -d --name osrm-sochi -p 5000:5000 -v "$OSRM_DIR:/data" osrm/osrm-backend osrm-routed --algorithm mld "$OSRM_FILE"
    else
      echo "OSRM folder not found, running backend with fallback routes..."
    fi
  fi
else
  echo "Docker not running, starting backend only..."
fi

echo "[2/3] Activating venv and installing dependencies..."
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi
source .venv/bin/activate
pip install -e . >/dev/null

echo "[3/3] Starting FastAPI server on http://localhost:8080 ..."
uvicorn app.main:app --reload --host 0.0.0.0 --port 8080