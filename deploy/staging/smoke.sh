#!/bin/sh
set -eu
cd "$(dirname "$0")"
domain=${STAGING_DOMAIN:-$(sed -n 's/^STAGING_DOMAIN=//p' .env)}
keys=${STAGING_API_KEYS:-$(sed -n 's/^STAGING_API_KEYS=//p' .env)}
key=${keys%%,*}
base="https://${domain:?Не задан домен}"
: "${key:?Не задан ключ}"

check() {
    expected=$1
    path=$2
    header=${3:-}
    code=$(printf '%s\n' "$header" | curl -sS --max-time 15 -H @- -o /dev/null -w '%{http_code}' "$base$path")
    if [ "$code" != "$expected" ]; then
        echo "$path: HTTP $code вместо $expected" >&2
        exit 1
    fi
    echo "$path: HTTP $code"
}

check 200 /v1/health
check 401 '/v1/search?q=test'
check 401 '/v1/search?q=test' 'X-Api-Key: invalid'
check 200 '/v1/search?q=test' "X-Api-Key: $key"
check 200 '/v1/reverse?lon=37.61&lat=55.75' "X-Api-Key: $key"
check 422 '/v1/reverse?lon=39.72&lat=43.58' "X-Api-Key: $key"
check 404 /docs
check 404 /demo/health

if [ "${1:-}" = "--routes" ]; then
    printf 'X-Api-Key: %s\n' "$key" | curl -fsS --max-time 15 -H @- \
        -H 'Content-Type: application/json' \
        -d '{"origin":{"type":"Point","coordinates":[37.581701,55.776371]},"destination":{"type":"Point","coordinates":[37.600241,55.727094]}}' \
        "$base/v1/routes" | python3 -c '
import json, sys
routes = json.load(sys.stdin)["routes"]
if not routes or len(routes[0]["maneuvers"]) < 2 or routes[0]["distanceMeters"] <= 0:
    sys.exit("Нет маршрута с манёврами от Белорусского вокзала до Парка Горького")
print("/v1/routes:", routes[0]["distanceMeters"], "м,", len(routes[0]["maneuvers"]), "манёвров")
'
fi
