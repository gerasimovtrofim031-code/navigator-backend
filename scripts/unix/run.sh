#!/usr/bin/env bash
# Запуск API без локального OSRM: поднимает только FastAPI.
set -e
cd "$(dirname "$0")/../.."

PORT="${PORT:-18081}"
HOST="${HOST:-127.0.0.1}"

if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi

source .venv/bin/activate
python -m pip install --upgrade pip >/dev/null
pip install -e . >/dev/null

if ! grep -q '^NAVIGATOR_API_KEYS=.' .env 2>/dev/null && [ -z "${NAVIGATOR_API_KEYS:-}" ]; then
  echo "Внимание: NAVIGATOR_API_KEYS не задан ни в .env, ни в окружении."
  echo "Все /v1-запросы, кроме /v1/health, будут отвечать 401."
  echo "Для локальной проверки: export NAVIGATOR_API_KEYS=local-smoke"
fi

echo "API: http://${HOST}:${PORT}/v1/  (документация: /docs)"
echo "Демо-стенд при APP_ENV=dev: http://${HOST}:${PORT}/"
exec uvicorn app.main:app --host "$HOST" --port "$PORT" --no-access-log
