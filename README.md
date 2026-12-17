# Navigator Backend — Сочи и Москва

[Автомобильный граф Москвы: сборка, проверка и обновление](deploy/osrm/README.md)

Основной API находится в `/v1`. Он использует GeoJSON `[lon, lat]` и форматы
из `docs/api/openapi.yaml` клиентского проекта Navigator.

Это отдельный репозиторий: клиент и источник истины по контракту живут в
соседнем `../frontend/` (`../frontend/docs/api/openapi.yaml`), копия для
передачи — `forBackend/`.

## Быстрый запуск

**Локальный стенд Москвы без VPS.** При установленном `.venv`, OSRM 5.27.1
(`osrm-routed` в PATH или `.venv/osrm/`) и [графе с индексом](deploy/osrm/README.md)
выполните `bash scripts/unix/run_moscow.sh`. Скрипт выбирает последний по имени
готовый каталог `osrm-data/` или указанный `GRAPH`. Слушает только localhost:
API `http://127.0.0.1:18158/v1/`, OSRM `15057`. Используется production-профиль
с локальным ключом `local-smoke` (переопределяется `LOCAL_API_KEY`).
Не публикуйте этот стенд в интернет. Для Android выполните
`adb reverse tcp:18158 tcp:18158` и задайте debug-сборке соответствующие
`navigator.api.baseUrl` и `navigator.api.key`. Снимок `roadworks.json`
подхватывается из каталога графа. Для оперативных данных экспортируйте пути
`TRAFFIC_SNAPSHOT_PATH` и `EVENTS_SNAPSHOT_PATH` перед запуском.

### Имитация московских пробок

```bash
.venv/bin/python -m pip install '.[osm]'
SIMULATE_TRAFFIC=1 SIMULATION_TIME=evening bash scripts/unix/run_moscow.sh
```

Первый запуск строит `traffic-network.jsonl` из `moscow.osm.pbf` (© OpenStreetMap
contributors, [ODbL](https://www.openstreetmap.org/copyright)). После замены PBF
в том же каталоге повторите `.venv/bin/python -m deploy.osrm.traffic_network "$GRAPH"`.
`SIMULATION_TIME=clock` (по умолчанию) использует московские часы и день недели,
`morning` и `evening` воспроизводят будний пик в 09:00 и 19:00. Скорости меняются
раз в минуту. Сценарии основаны на [исследовании Москвы за 2014 год](https://yandex.ru/company/researches/2014/ya_traffic_msk_2014):
направления, часы пик, выходные и примерно пятикратное замедление на отдельных
магистралях. Скорости и локальные колебания синтетические. Это не архив замеров.

Режим работает только в `dev` для Москвы с отдельной SQLite. Заданный файл
`TRAFFIC_SNAPSHOT_PATH` имеет приоритет, даже если он недоступен. В `/traffic`
идентификаторы начинаются с `fixture-sim-`, покрытие относится к модельной сети.
На мелком масштабе видны только крупные дороги. ETA и progress используют
совпадающие направленные рёбра, `avoidTraffic` сортирует варианты OSRM по ETA.

Скрипты разделены по платформам: `scripts/unix/` для Linux и macOS,
`scripts/windows/` для Windows. Оба набора работают из корня проекта и
запускают API на порту `18081` (переопределяется `PORT`, адрес — `HOST`).

**Linux / macOS:**

```bash
cd backend
test -f .env || cp .env.example .env   # проверьте NAVIGATOR_API_KEYS и OSRM_BASE_URL
chmod +x scripts/unix/run.sh scripts/unix/start_all.sh
./scripts/unix/run.sh                  # только API, внешний OSRM из .env
# или
./scripts/unix/start_all.sh            # локальный OSRM в Docker, если он доступен
```

**Windows (cmd или двойной клик):**

```bat
cd backend
if not exist .env copy .env.example .env
scripts\windows\run.bat
rem или
scripts\windows\start_all.bat
```

Скрипты создают `.venv`, ставят зависимости и запускают `app.main:app`.
После старта:

- `http://127.0.0.1:18081/` — веб-стенд, только при `APP_ENV=dev`;
- `http://127.0.0.1:18081/docs` — документация API;
- `http://127.0.0.1:18081/v1/health` — проверка без ключа.

Для локального OSRM задайте каталог с графом (`OSRM_DIR`, по умолчанию
`~/osrm-data`; на Windows — `%USERPROFILE%\osrm-data`), файл графа
(`OSRM_GRAPH`, по умолчанию `/data/south-fed-district-latest.osrm`) и имя
контейнера (`OSRM_CONTAINER`). Если Docker недоступен, `start_all` работает
как `run` и использует `OSRM_BASE_URL` из `.env`: демо-пробки строятся по
запасной геометрии, а `/v1/routes` вернёт `503 upstream_unavailable`, если
внешний OSRM тоже недоступен.

## Локальный запуск

```bash
cd "/home/guarde/code/projects/Navigator/backend"
python3 -m venv /tmp/opencode/navigator-backend-venv
/tmp/opencode/navigator-backend-venv/bin/python -m pip install .
```

Запускайте один регион за раз на порту `18081`. Для ручной проверки используется
публичный автомобильный OSRM. Для локального OSRM замените `OSRM_BASE_URL` на
`http://127.0.0.1:5000` и используйте граф выбранного региона.

**Сочи** — Морской порт Сочи → Ж/Д вокзал Сочи:

```bash
APP_ENV=dev NAVIGATOR_TEST_REGION=sochi TRAFFIC_FIXTURE_MODE=fresh \
  NAVIGATOR_API_KEYS=local-smoke OSRM_BASE_URL=https://routing.openstreetmap.de/routed-car \
  /tmp/opencode/navigator-backend-venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 18081 --no-access-log
```

**Москва** — Белорусский вокзал → Парк Горького:

```bash
APP_ENV=dev NAVIGATOR_TEST_REGION=moscow TRAFFIC_FIXTURE_MODE=fresh \
  NAVIGATOR_API_KEYS=local-smoke OSRM_BASE_URL=https://routing.openstreetmap.de/routed-car \
  /tmp/opencode/navigator-backend-venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 18081 --no-access-log
```

В dev без `NAVIGATOR_TEST_REGION` выбирается Сочи. Вне dev тестовый регион
и фикстуры игнорируются. Профиль `APP_ENV=staging-moscow` задаёт границы
Москвы без тестового каталога ([запуск с HTTPS](deploy/staging/README.md)).
Для `APP_ENV=production` регион по умолчанию — Москва, явный выбор через
`NAVIGATOR_REGION=moscow` или `sochi`. Задайте `NAVIGATOR_API_KEYS`,
`OSRM_BASE_URL`, `ROUTE_DB_PATH` (SQLite в постоянном томе), для Москвы
также `GEOCODER_DB_PATH` (файл `places.sqlite3` из инструкции выше).
При отсутствии ключей, недоступном хранилище или пустом индексе Москвы
production-сервис не запускается. Для других окружений вне dev без указания
региона сохраняется прежний каталог Сочи.
Координаты тестовых мест и дорожная геометрия — данные OpenStreetMap
(© OpenStreetMap contributors).

`OSRM_WALK_BASE_URL` и `OSRM_BIKE_BASE_URL` опциональны и должны обслуживать
соответствующие профили.
`NAVIGATOR_API_KEYS` принимает список ключей через запятую. `/v1/health` доступен
без ключа; остальные запросы требуют `X-Api-Key`.

Для Android-эмулятора или телефона с подключением через ADB: `adb reverse tcp:18081 tcp:18081`, затем укажите
`navigator.api.baseUrl=http://127.0.0.1:18081/v1/` и
`navigator.api.key=local-smoke` в параметрах debug-сборки.

Поиск `/v1` работает по каталогу выбранного города. ETA использует скорости
свежего снимка на совпавших рёбрах, для остальных — времена OSRM.
С `avoidTraffic` варианты OSRM сортируются по этому прогнозу.
Если маршрута нет, `/v1/routes` возвращает `200` с
пустым списком; если OSRM недоступен — `503 upstream_unavailable`. Кэш
маршрутов без `ROUTE_DB_PATH` и лимиты запросов хранятся в памяти одного процесса.
Активный маршрут продлевается на 25 минут при каждом успешном progress. Отдельное
веб-демо Сочи использует `/demo` и доступно только при `APP_ENV=dev`.

Проверки API: `/tmp/opencode/navigator-backend-venv/bin/python -m unittest -v test_contract`.

## Дорожные события и оценка поездки

Для [открытого слоя строительства из OSM](deploy/osrm/README.md) задайте
`OSM_ROADWORKS_PATH`. Для оперативных событий и скоростей используется
[отдельный загрузчик снимков](deploy/staging/README.md).

`POST /v1/routes/{routeId}/rating` принимает `{"stars":4}` для действующего
маршрута. В SQLite остаются оценка и SHA-256 случайного ID маршрута.
Повторный запрос возвращает первую оценку. Без SQLite в dev запись
существует только в памяти вместе с маршрутом.

## Тестовые пробки

В режиме `fresh` запрос `GET /v1/traffic` с `zoom=15` и тестовым ключом вернёт
шесть сегментов вдоль контрольного маршрута выбранного города:

| Регион | `bbox` |
| --- | --- |
| Сочи | `39.70,43.57,39.75,43.60` |
| Москва | `37.55,55.72,37.63,55.79` |

В каждом городе есть заторы `0–4` и отдельный участок без измерений
(`speedKph: null`, `coverage: 0`). Покрытие в ответе — среднее по сегментам,
пересекающим `bbox`. `/v1/health` помечает источник как тестовый; у ответа
`/v1/traffic` есть заголовок `X-Navigator-Traffic-Source: fixture`.

`TRAFFIC_FIXTURE_MODE=stale` возвращает те же сегменты с истёкшим `expiresAt`,
`off` (по умолчанию) выключает тестовый источник. За пределами `APP_ENV=dev`
режим тестовых пробок игнорируется.
