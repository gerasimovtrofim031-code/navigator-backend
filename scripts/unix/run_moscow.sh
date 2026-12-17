#!/usr/bin/env bash
# Локальная проверка production-профиля Москвы без Docker и внешнего сервера.
set -euo pipefail
cd "$(dirname "$0")/../.."
python=${PYTHON:-.venv/bin/python}
router=${OSRM_ROUTED:-osrm-routed}
if [[ -z ${OSRM_ROUTED:-} && -x .venv/osrm/osrm-routed ]]; then
    router=$PWD/.venv/osrm/osrm-routed
fi
graph=${GRAPH:-}
if [[ -z $graph ]]; then
    for candidate in osrm-data/*; do
        if [[ -s $candidate/moscow.osrm.mldgr && -s $candidate/places.sqlite3 ]]; then
            graph=$candidate
        fi
    done
fi
if [[ -z $graph || ! -s $graph/moscow.osrm.mldgr || ! -s $graph/places.sqlite3 ]]; then
    echo 'Задайте GRAPH: нужен каталог с графом MLD и places.sqlite3 (deploy/osrm/README.md).' >&2
    exit 1
fi
port=${PORT:-18158}
osrm_port=${OSRM_PORT:-15057}
export APP_ENV=production NAVIGATOR_REGION=moscow TRAFFIC_FIXTURE_MODE=off
export NAVIGATOR_API_KEYS=${LOCAL_API_KEY:-local-smoke}
export OSRM_BASE_URL="http://127.0.0.1:$osrm_port"
export GEOCODER_DB_PATH="$graph/places.sqlite3" ROUTE_DB_PATH="$PWD/osrm-data/local-moscow.sqlite3"
export OSM_ROADWORKS_PATH="$graph/roadworks.json"
export TRAFFIC_SNAPSHOT_PATH="${TRAFFIC_SNAPSHOT_PATH:-}" EVENTS_SNAPSHOT_PATH="${EVENTS_SNAPSHOT_PATH:-}"
if [[ ${SIMULATE_TRAFFIC:-0} == 1 && -z $TRAFFIC_SNAPSHOT_PATH ]]; then
    export APP_ENV=dev NAVIGATOR_TEST_REGION=moscow SIMULATION_NETWORK="$graph/traffic-network.jsonl"
    export ROUTE_DB_PATH="$PWD/osrm-data/local-moscow-sim.sqlite3"
    if [[ ! -s $SIMULATION_NETWORK ]]; then
        "$python" -m deploy.osrm.traffic_network "$graph"
    fi
fi
umask 077
LD_LIBRARY_PATH="$PWD/.venv/osrm${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
    "$router" --ip 127.0.0.1 --port "$osrm_port" --algorithm mld --verbosity WARNING "$graph/moscow.osrm" &
router_pid=$!
trap 'kill "$router_pid" 2>/dev/null || true' EXIT
trap 'exit 130' INT TERM
"$python" - "$router_pid" <<'PY'
import os, sys, time, urllib.request
for _ in range(100):
    os.kill(int(sys.argv[1]), 0)
    try:
        with urllib.request.urlopen(os.environ["OSRM_BASE_URL"] + "/nearest/v1/driving/37.61,55.76", timeout=1):
            break
    except OSError:
        time.sleep(.1)
else:
    raise SystemExit("OSRM не готов")
PY
kill -0 "$router_pid"
"$python" -m uvicorn app.main:app --host 127.0.0.1 --port "$port" --no-access-log
