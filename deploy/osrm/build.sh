#!/bin/sh
# Новый граф всегда собирается отдельно от работающего.
set -eu
cd "$(dirname "$0")/../.."
root=$PWD/osrm-data
mkdir -p "$root"
dir=$(mktemp -d "$root/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
echo "Каталог сборки: $dir"
cd "$dir"

if [ "$#" -eq 0 ]; then
    url=https://download.geofabrik.de/russia/central-fed-district/central-fed-district-latest.osm.pbf
    curl -fsSL --retry 3 "$url.md5" -o source.md5
    curl -fsSL --retry 3 "$url" -o central-fed-district-latest.osm.pbf
    md5sum -c source.md5
    source=$PWD/central-fed-district-latest.osm.pbf
else
    source=$1
    case "$source" in /*) ;; *) echo "Нужен абсолютный путь к PBF" >&2; exit 1 ;; esac
fi

sha256sum "$source" > source.sha256
osmium fileinfo "$source" > source.txt
osmium extract -b 37.15,55.38,38.13,56.12 -s smart -S types=restriction \
    --set-bounds "$source" -o moscow.osm.pbf
if [ "$#" -eq 0 ]; then rm central-fed-district-latest.osm.pbf; fi

threads=${OSRM_THREADS:-4}
run() {
    if [ -n "${OSRM_PROFILE:-}" ]; then
        "$@"
    else
        docker run --rm --user "$(id -u):$(id -g)" -v "$dir:/data" -w /data \
            ghcr.io/project-osrm/osrm-backend:v5.27.1 "$@"
    fi
}
run osrm-extract --version > version.txt
run osrm-extract -t "$threads" -p "${OSRM_PROFILE:-/opt/car.lua}" moscow.osm.pbf
run osrm-partition -t "$threads" moscow.osrm
run osrm-customize -t "$threads" moscow.osrm
run osrm-routed --algorithm mld --ip 127.0.0.1 --port 15051 moscow.osrm --trial
echo "Граф собран: $dir"
