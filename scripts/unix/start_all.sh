#!/usr/bin/env bash
# Запуск локального OSRM в Docker (если он доступен) и API поверх него.
set -e
cd "$(dirname "$0")/../.."

PORT="${PORT:-18081}"
HOST="${HOST:-127.0.0.1}"
OSRM_CONTAINER="${OSRM_CONTAINER:-osrm-navigator}"
OSRM_DIR="${OSRM_DIR:-$HOME/osrm-data}"
# Граф OSRM внутри контейнера. Для Москвы укажите свой файл, например
# OSRM_GRAPH=/data/central-fed-district-latest.osrm
OSRM_GRAPH="${OSRM_GRAPH:-/data/south-fed-district-latest.osrm}"

echo "[1/3] Проверяю Docker и локальный OSRM..."
osrm_ready=0
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  if docker inspect "$OSRM_CONTAINER" >/dev/null 2>&1; then
    if docker start "$OSRM_CONTAINER" >/dev/null 2>&1; then
      echo "Контейнер $OSRM_CONTAINER запущен."
      osrm_ready=1
    fi
  elif [ -d "$OSRM_DIR" ]; then
    if docker run -d --name "$OSRM_CONTAINER" -p 5000:5000 \
      -v "$OSRM_DIR:/data" osrm/osrm-backend \
      osrm-routed --algorithm mld "$OSRM_GRAPH" >/dev/null 2>&1; then
      echo "Контейнер $OSRM_CONTAINER создан на графе $OSRM_GRAPH."
      osrm_ready=1
    fi
  else
    echo "Каталог $OSRM_DIR не найден."
  fi
else
  echo "Docker недоступен."
fi

if [ "$osrm_ready" -eq 1 ]; then
  export OSRM_BASE_URL="${OSRM_BASE_URL:-http://127.0.0.1:5000}"
else
  echo "Локальный OSRM не запущен: используется OSRM_BASE_URL из .env,"
  echo "демо-пробки строятся по запасной геометрии, /v1/routes вернёт 503,"
  echo "если внешний OSRM тоже недоступен."
fi

echo "[2/3] Ставлю зависимости..."
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi
source .venv/bin/activate
python -m pip install --upgrade pip >/dev/null
pip install -e . >/dev/null

if ! grep -q '^NAVIGATOR_API_KEYS=.' .env 2>/dev/null && [ -z "${NAVIGATOR_API_KEYS:-}" ]; then
  echo "Внимание: NAVIGATOR_API_KEYS не задан ни в .env, ни в окружении."
  echo "Все /v1-запросы, кроме /v1/health, будут отвечать 401."
fi

echo "[3/3] FastAPI: http://${HOST}:${PORT}/v1/  (документация: /docs)"
exec uvicorn app.main:app --host "$HOST" --port "$PORT" --no-access-log
