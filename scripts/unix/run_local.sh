#!/usr/bin/env bash
# Локальный API и OSRM без Docker и внешнего сервера.
set -euo pipefail
cd "$(dirname "$0")/../.."
city=${1:?Укажите moscow или sochi}
case "$city" in
    moscow) port=${PORT:-18158}; osrm_port=${OSRM_PORT:-15057}; probe=37.61,55.76 ;;
    sochi) port=${PORT:-18159}; osrm_port=${OSRM_PORT:-15058}; probe=39.72,43.58 ;;
    *) echo 'Укажите moscow или sochi' >&2; exit 1 ;;
esac
ready() {
    [[ -s $1/$city.osrm.mldgr && -s $1/$city.osrm.cell_metrics ]] &&
        [[ $city == sochi || -s $1/places.sqlite3 ]]
}
python=${PYTHON:-.venv/bin/python}
router=${OSRM_ROUTED:-osrm-routed}
if [[ -z ${OSRM_ROUTED:-} && -x .venv/osrm/osrm-routed ]]; then
    router=$PWD/.venv/osrm/osrm-routed
fi
graph=${GRAPH:-}
if [[ -z $graph ]]; then
    for candidate in osrm-data/*; do
        if ready "$candidate"; then
            graph=$candidate
        fi
    done
fi
if [[ -z $graph ]] || ! ready "$graph"; then
    echo "Задайте GRAPH: нужен граф MLD для $city, для Москвы также places.sqlite3 (README.md)." >&2
    exit 1
fi
export APP_ENV=production NAVIGATOR_REGION="$city" TRAFFIC_FIXTURE_MODE=off
export NAVIGATOR_API_KEYS=${LOCAL_API_KEY:-local-smoke}
export OSRM_BASE_URL="http://127.0.0.1:$osrm_port"
export GEOCODER_DB_PATH="$graph/places.sqlite3" ROUTE_DB_PATH="$PWD/osrm-data/local-$city.sqlite3"
export OSM_ROADWORKS_PATH="$graph/roadworks.json"
export TRAFFIC_SNAPSHOT_PATH="${TRAFFIC_SNAPSHOT_PATH:-}" EVENTS_SNAPSHOT_PATH="${EVENTS_SNAPSHOT_PATH:-}"
if [[ ${SIMULATE_TRAFFIC:-0} == 1 && -z $TRAFFIC_SNAPSHOT_PATH ]]; then
    export APP_ENV=dev NAVIGATOR_TEST_REGION="$city" SIMULATION_NETWORK="$graph/traffic-network.jsonl"
    export ROUTE_DB_PATH="$PWD/osrm-data/local-$city-sim.sqlite3"
    if [[ ! -s $SIMULATION_NETWORK || $graph/$city.osm.pbf -nt $SIMULATION_NETWORK ]]; then
        "$python" -m deploy.osrm.traffic_network "$graph" "$city"
    fi
fi
umask 077
LD_LIBRARY_PATH="$PWD/.venv/osrm${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
    "$router" --ip 127.0.0.1 --port "$osrm_port" --algorithm mld --verbosity WARNING "$graph/$city.osrm" &
router_pid=$!
trap 'kill "$router_pid" 2>/dev/null || true' EXIT
trap 'exit 130' INT TERM
"$python" - "$router_pid" "$probe" <<'PY'
import os, sys, time, urllib.request
for _ in range(100):
    os.kill(int(sys.argv[1]), 0)
    try:
        with urllib.request.urlopen(os.environ["OSRM_BASE_URL"] + "/nearest/v1/driving/" + sys.argv[2], timeout=1):
            break
    except OSError:
        time.sleep(.1)
else:
    raise SystemExit("OSRM не готов")
PY
kill -0 "$router_pid"
"$python" -m uvicorn app.main:app --host 127.0.0.1 --port "$port" --no-access-log
