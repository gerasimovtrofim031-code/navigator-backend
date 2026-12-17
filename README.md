# Navigator Backend — Сочи и Москва

[Автомобильные графы Москвы и Сочи](deploy/osrm/README.md)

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

### Динамическая имитация пробок: Сочи и Москва

Оба стенда запускаются локально и могут работать одновременно. Команды ниже
выполняются из `backend/` на Linux. Нужны Python 3.11+, `osmium-tool`, `curl`,
`md5sum`, `sha256sum`, Docker для сборки графа и `osrm-routed` 5.27.1 для
запуска. Вместо Docker можно использовать OSRM 5.27.1 в `PATH` и задать
`OSRM_PROFILE` — абсолютный путь к `car.lua` из той же версии с каталогом `lib/`.

**1. Подготовить окружение и граф выбранного города.** Готовый граф можно
использовать повторно. Сборщик скачивает региональный PBF с Geofabrik,
проверяет MD5 и создаёт новый каталог в `osrm-data/`. Если файл уже есть,
передайте абсолютный путь к нему первым аргументом `build.sh`.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install '.[osm]'
REGION=sochi sh deploy/osrm/build.sh
```

Для Москвы дополнительно нужен [индекс адресов](deploy/osrm/README.md).
В Сочи поиск использует локальный каталог, отдельный индекс не требуется.

```bash
REGION=moscow sh deploy/osrm/build.sh
# Подставьте каталог из строки «Граф собран» московской сборки:
GRAPH=/absolute/path/to/moscow-graph
.venv/bin/python -m deploy.osrm.index "$GRAPH"
```

**2. Запустить нужный стенд** (для двух городов используйте два терминала).

```bash
SIMULATE_TRAFFIC=1 SIMULATION_TIME=evening bash scripts/unix/run_sochi.sh
SIMULATE_TRAFFIC=1 SIMULATION_TIME=evening bash scripts/unix/run_moscow.sh
```

| Город | API для debug-сборки | OSRM | Исходный файл в каталоге графа |
| --- | --- | --- | --- |
| Сочи | `http://127.0.0.1:18159/v1/` | `15058` | `sochi.osm.pbf` |
| Москва | `http://127.0.0.1:18158/v1/` | `15057` | `moscow.osm.pbf` |

Скрипты выбирают последний по имени подходящий каталог. Переопределения:
`GRAPH`, `PORT`, `OSRM_PORT`, `OSRM_ROUTED`, `LOCAL_API_KEY`. Остановка — Ctrl+C.
Без `SIMULATE_TRAFFIC=1` скрипты запускают production-профиль без имитации.
Отдельный старый стенд на `18081` переключать не требуется.

Первый запуск строит `traffic-network.jsonl` из PBF графа (© OpenStreetMap
contributors, [ODbL](https://www.openstreetmap.org/copyright)). Если PBF новее,
индекс перестраивается при запуске. Для ручного обновления остановите стенд,
выполните `.venv/bin/python -m deploy.osrm.traffic_network "$GRAPH" sochi`
или укажите `moscow` и запустите заново. Используйте разные каталоги для городов.

**Как устроена модель.** Геометрия и одностороннее движение взяты из OSM.
`SIMULATION_TIME=clock` (по умолчанию) использует московские часы и день недели,
`morning` и `evening` воспроизводят будний пик в 09:00 и 19:00. Скорости меняются
раз в минуту при стандартном `TRAFFIC_TTL_SECONDS=60`. Утром сильнее замедляется
поток к центру, вечером — от центра. Модель Москвы опирается на
[исследование за 2014 год](https://yandex.ru/company/researches/2014/ya_traffic_msk_2014).
Для Сочи приняты сценарные допущения: повышенная нагрузка на Курортном проспекте,
улице Ленина, Сухумском и Новороссийском шоссе и ряде центральных улиц;
дневное движение усиливается в выходные и с июня по сентябрь. Для Сочи
калибровки по фактическим замерам нет. Скорости в обоих городах синтетические.

Режим работает только в `dev` с отдельной SQLite для каждого города. Заданный файл
`TRAFFIC_SNAPSHOT_PATH` имеет приоритет, даже если он недоступен. В `/traffic`
идентификаторы начинаются с `fixture-sim-`, покрытие относится к модельной сети.
На мелком масштабе видны только крупные дороги. ETA и progress используют
совпадающие направленные рёбра, `avoidTraffic` сортирует варианты OSRM по ETA.
Уровни `congestion` — от 0 (свободно) до 4 (сильный затор). `coverageRatio=1`
в `/health` относится только к модельной сети. Доля совпадений на маршруте
может быть ниже; на остальных участках остаётся время OSRM.

**3. Проверить API и подключить Android.** Пример для Сочи:

```bash
api=http://127.0.0.1:18159/v1
key="X-Api-Key: ${LOCAL_API_KEY:-local-smoke}"
curl -fsS "$api/health"
curl -fsS -H "$key" "$api/traffic?bbox=39.70,43.57,39.75,43.60&zoom=15"
curl -fsS -H "$key" -H 'Content-Type: application/json' "$api/routes" \
  -d '{"origin":{"type":"Point","coordinates":[39.718641,43.581127]},"destination":{"type":"Point","coordinates":[39.728483,43.591286]},"options":{"avoidTraffic":true}}'
adb reverse tcp:18159 tcp:18159
cd ../frontend
./gradlew :app:androidApp:assembleDebug -Pnavigator.api.baseUrl="$api/" \
  -Pnavigator.api.key="${LOCAL_API_KEY:-local-smoke}"
```

При нескольких подключениях укажите `adb -s SERIAL reverse ...`. Для Москвы
замените порт на `18158` и возьмите московский `bbox` из таблицы ниже.
На карте проверяйте метку «Тест», в API — `fixture-sim-` в ID и
`X-Navigator-Traffic-Source: fixture`. В вариантах с рассчитанным трафиком
появляется `tag: "Тест пробок"`. Проверки из `backend/`:
`.venv/bin/python -m unittest -q test_contract`.

### Обычные скрипты запуска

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

## Статические тестовые пробки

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
`off` (по умолчанию) выключает статические фикстуры. За пределами `APP_ENV=dev`
режим тестовых пробок игнорируется.
