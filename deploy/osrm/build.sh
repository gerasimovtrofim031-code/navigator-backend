#!/bin/sh
# Новый граф всегда собирается отдельно от работающего.
set -eu
city=${REGION:-moscow}
case "$city" in
    moscow) district=central-fed-district; bounds=37.15,55.38,38.13,56.12 ;;
    sochi) district=south-fed-district; bounds=39.48,43.32,40.40,43.90 ;;
    *) echo "REGION: moscow или sochi" >&2; exit 1 ;;
esac
cd "$(dirname "$0")/../.."
root=$PWD/osrm-data
mkdir -p "$root"
dir=$(mktemp -d "$root/$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
echo "Каталог сборки: $dir"
cd "$dir"

if [ "$#" -eq 0 ]; then
    url=https://download.geofabrik.de/russia/$district/$district-latest.osm.pbf
    curl -fsSL --retry 3 "$url.md5" -o source.md5
    curl -fsSL --retry 3 "$url" -o "$district-latest.osm.pbf"
    md5sum -c source.md5
    source=$PWD/$district-latest.osm.pbf
else
    source=$1
    case "$source" in /*) ;; *) echo "Нужен абсолютный путь к PBF" >&2; exit 1 ;; esac
fi

sha256sum "$source" > source.sha256
osmium fileinfo "$source" > source.txt
osmium extract -b "$bounds" -s smart -S types=restriction \
    --set-bounds "$source" -o "$city.osm.pbf"
if [ "$#" -eq 0 ]; then rm "$source"; fi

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
run osrm-extract -t "$threads" -p "${OSRM_PROFILE:-/opt/car.lua}" "$city.osm.pbf"
run osrm-partition -t "$threads" "$city.osrm"
run osrm-customize -t "$threads" "$city.osrm"
run osrm-routed --algorithm mld --ip 127.0.0.1 --port 15051 "$city.osrm" --trial
echo "Граф собран: $dir"
