# Автомобильные графы Москвы и Сочи

Для Сочи используйте `REGION=sochi sh deploy/osrm/build.sh`. Источник —
[ЮФО, Geofabrik](https://download.geofabrik.de/russia/south-fed-district.html),
© [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL.
Вырезка `39.48,43.32,40.40,43.90` включает запас вокруг зоны API.
Сохраняйте `sochi.osm.pbf` и все `sochi.osrm.*` вместе. Для запуска и проверки
см. [инструкции для обоих городов](../../README.md). Индекс адресов, слой
строительства и контрольные маршруты ниже относятся к Москве.

## Экспорт для Android

После сборки MLD укажите каталоги каждого города. Из корня backend:

```bash
assets=../frontend/app/androidApp/src/main/assets/routing
python3 -m deploy.osrm.android_graph "$SOCHI_GRAPH/sochi.osrm" "$assets/sochi.nvg"
python3 -m deploy.osrm.android_graph "$MOSCOW_GRAPH/moscow.osrm" "$assets/moscow.nvg"
```

Экспортёр рассчитан на бинарный формат OSRM **5.27.1**, little-endian,
стандартный `car.lua`. Используйте все файлы одной сборки до применения
каких-либо динамических весов. NVG1 содержит геометрию направленных дорог,
разрешённые переходы с временем проезда и инструкциями, признак платности
и сетку привязки. Android читает файлы непосредственно из APK. После
обновления графа повторите экспорт и сборку приложения. Производные данные
распространяйте на условиях [ODbL](https://www.openstreetmap.org/copyright).

## Москва (по умолчанию)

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

### Долгосрочные работы на дорогах Москвы

Для картографического слоя используйте ту же вырезку `moscow.osm.pbf`.
В окружении сборки выполните `python -m pip install '.[osm]'` и
`python -m deploy.osrm.roadworks "$GRAPH"`. Укажите API путь
`OSM_ROADWORKS_PATH=$GRAPH/roadworks.json` или подключите
`compose.roadworks.yaml` вместе с `compose.geocoder.yaml` на staging.

Источник — [OpenStreetMap через Geofabrik](https://download.geofabrik.de/russia/central-fed-district.html),
© OpenStreetMap contributors, [ODbL](https://www.openstreetmap.org/copyright).
Сохраняйте атрибуцию при публикации, производную базу распространяйте
на условиях ODbL. [highway=construction](https://wiki.openstreetmap.org/wiki/Tag:highway%3Dconstruction)
включает новые дороги. Это отметки строительства, которые не доказывают
факт оперативного перекрытия существующей улицы.

Время среза оценивается по последнему изменению линии в PBF. Слой отключается
через семь суток, отдельные объекты — раньше при наличии `opening_date`
или `end_date`. Обновляйте вместе с графом. Поля `validFrom` и `validTo`
задают окно показа, реальные сроки работ могут отличаться. `/v1/health`
сохраняет статус оперативного источника событий независимо от этого слоя.
Если видимых строек нет и оперативный источник недоступен, `/events` сообщает
о недоступности данных.

Для оперативных перекрытий ориентиром служит [карта Московского транспорта](https://transport.mos.ru/mostrans/closures).
Публичный просмотр карты не подтверждает право переиздания данных. Открытый
поток скоростей и разрешение на импорт перекрытий не подтверждены.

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
