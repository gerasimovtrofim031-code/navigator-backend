# Navigator Backend — инструкции для работы в репозитории

FastAPI-сервис `/v1` для клиента навигатора: OSRM-маршруты, map matching,
поиск по локальному каталогу мест, тестовые пробки. Состояние (маршруты,
лимиты, каталог) хранится в памяти процесса. Клиент и контракт — в соседнем
репозитории `../frontend/`.

## Команды

```bash
# Окружение и установка
python3 -m venv /tmp/opencode/navigator-backend-venv
/tmp/opencode/navigator-backend-venv/bin/python -m pip install .

# Запуск (один регион, порт 18081)
APP_ENV=dev NAVIGATOR_TEST_REGION=sochi TRAFFIC_FIXTURE_MODE=fresh \
  NAVIGATOR_API_KEYS=local-smoke OSRM_BASE_URL=https://routing.openstreetmap.de/routed-car \
  /tmp/opencode/navigator-backend-venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 18081

# Контрактные тесты
/tmp/opencode/navigator-backend-venv/bin/python -m unittest -v test_contract
```

`NAVIGATOR_TEST_REGION=moscow` переключает каталог, границы и тестовые пробки
на Москву. Без переменной выбирается Сочи.

## Контракт

- Источник истины — `../frontend/docs/api/openapi.yaml`; эталонные ответы —
  `../frontend/docs/api/examples/*.json`. Копия для бэкенда — `forBackend/`,
  пересборка описана в конце `forBackend/README.md`.
- Координаты — GeoJSON `[lon, lat]`, WGS84, 6 знаков. `null` означает «нет
  данных», а не ноль (`speedKph`, `coverage`).
- Единый конверт ошибок: `{requestId, error{type, message, retryable}}`;
  `/v1/health` доступен без ключа, остальное требует `X-Api-Key`.
- Ошибки — безопасные русские тексты без стектрейсов и внутренних адресов.

## Правила

- Тестовые каталог, маршруты и пробки включаются только при `APP_ENV=dev`;
  вне dev фикстуры и переключение региона игнорируются.
- Не коммитить `.env`, ключи и адреса приватных OSRM; всё через переменные
  окружения (`NAVIGATOR_API_KEYS`, `OSRM_BASE_URL`).
- Сервис рассчитан на один процесс: маршруты, лимиты и состояние health
  хранятся в памяти. Не запускать `uvicorn --workers > 1` без переноса
  состояния во внешнее хранилище.
- Состояние ответа не должно противоречить данным: если пробок нет
  (`coverage = 0`), ETA не выдаётся за ETA с учётом пробок.
- Меняя формат ответа, сначала обновляй контракт в `../frontend/docs/api`,
  затем `forBackend/`, и добавляй запись в `test_contract.py`.
