# Автомобильный граф Москвы

Источник: [ЦФО, Geofabrik](https://download.geofabrik.de/russia/central-fed-district.html),
© [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL.
Вырезка `37.15,55.38,38.13,56.12` шире зоны API: маршруты могут проходить
за МКАД. `osmium extract` сохраняет дороги целиком и дополняет отношения
`restriction`. Профиль `car.lua`, алгоритм MLD. Время проезда без пробок.

## Сборка

Из корня backend на Linux нужны `osmium-tool`, curl, coreutils, Docker и
Python 3. Сборка загружает весь ЦФО, сверяет MD5 от поставщика и удаляет
исходный PBF после вырезки. Оставьте несколько ГБ для данных и предыдущей версии.

```sh
sh deploy/osrm/build.sh
# Или из уже проверенного снимка ЦФО:
sh deploy/osrm/build.sh /absolute/path/central-fed-district.osm.pbf
```

Каждый запуск создаёт отдельный `osrm-data/<дата>-<суффикс>` и печатает
его путь. `source.txt`, `source.sha256` и `version.txt` фиксируют исходник
и версию движка. Сохраняйте вместе все `moscow.osrm.*` одного запуска.
Если памяти мало, задайте `OSRM_THREADS=2`. Для запуска без Docker установите
OSRM 5.27.1 в PATH и задайте `OSRM_PROFILE` абсолютным путём к его `car.lua`
с соседним каталогом `lib`.

### Индекс поиска и обратного геокодирования

После сборки графа из корня backend выполните в Python-окружении проекта
`python -m deploy.osrm.index "$GRAPH"`, где `GRAPH` — абсолютный путь
к каталогу сборки. Нужны SQLite с FTS5 и `osmium`. Индекс `places.sqlite3`
содержит точки, улицы и центры объектов OSM. Ближайший адрес ищется в
радиусе 80 м, за пределами возвращаются координаты.
Для локального `APP_ENV=staging-moscow` задайте `GEOCODER_DB_PATH=$GRAPH/places.sqlite3`.
Для staging добавьте `:compose.geocoder.yaml` к значению `COMPOSE_FILE`
и пересоздайте API после замены файла. У пользователя контейнера с UID 10001
должно быть право чтения файла. Индекс обновляйте вместе с графом.

## Проверка перед переключением

Подставьте напечатанный абсолютный путь в `GRAPH`:

```sh
GRAPH=/absolute/path/to/osrm-data/revision
docker run --rm -p 127.0.0.1:15050:5000 -v "$GRAPH:/data:ro" \
  ghcr.io/project-osrm/osrm-backend:v5.27.1 \
  osrm-routed --algorithm mld /data/moscow.osrm
# Без Docker вместо команды выше:
osrm-routed --ip 127.0.0.1 --port 15050 --algorithm mld "$GRAPH/moscow.osrm"
```

В другом терминале выполните `python3 deploy/osrm/check.py http://127.0.0.1:15050`.
Проверяются названия дорог и длины участков в центре, на ТТК и МКАД,
односторонние съезды [МКАД](https://www.openstreetmap.org/way/8104000)
и [ТТК](https://www.openstreetmap.org/way/11293654), объезды запрещённых
левых поворотов [с Олимпийского](https://www.openstreetmap.org/relation/20400)
и [с Люблинской](https://www.openstreetmap.org/relation/35776).
При расхождениях проверьте изменения организации движения и самих объектов
OSM до замены контрольных точек. Для локального backend задайте
`OSRM_BASE_URL=http://127.0.0.1:15050`.

## Обновление и откат

1. Еженедельно и после изменений развязок повторите сборку в новом каталоге.
   Сверьте дату данных в `source.txt`, проверьте новую версию на отдельном
   порту. Не меняйте файлы работающего графа.
2. Для [staging](../staging/README.md) сохраните старый `STAGING_GRAPH_DIR`,
   укажите новый каталог и `COMPOSE_FILE=compose.yaml:compose.osrm.yaml`
   в `deploy/staging/.env`. Выполните из `deploy/staging` `sh deploy.sh`.
   При пересоздании маршрутизатора возможен короткий перерыв.
3. Выполните `sh smoke.sh --routes`: скрипт проверит `POST /v1/routes`
   от Белорусского вокзала до Парка Горького с манёврами. При ошибке верните старый
   каталог и повторите `sh deploy.sh`. Удаляйте старые снимки только после
   приёмки, сохраняя последнюю рабочую версию.
