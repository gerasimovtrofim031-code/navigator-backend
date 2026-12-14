# Staging Москвы

На сервере нужны Docker Engine с Compose v2.17+ или v5, OpenSSL и curl.
Направьте DNS домена на сервер (проверьте также AAAA), откройте TCP 80 и 443
для Caddy. Скопируйте репозиторий backend без локальных `.env` и `.venv`.
Из корня backend выполните, заменив домен своим:

```sh
cd deploy/staging
sh deploy.sh staging.example.org
sh smoke.sh
```

При первом запуске создаётся закрытый `.env` со случайным тестовым ключом.
Для ручной настройки скопируйте `.env.example` в `.env` с правами 600,
задайте домен без схемы и пути, ключи через запятую без пробелов (по одному
`openssl rand -hex 32` на устройство). Значения записывайте без кавычек.
Для маршрутов укажите `STAGING_OSRM_URL` с адресом московского OSRM,
доступным из контейнера. По умолчанию маршрутизатор не подключён.
Для запуска со [своим графом Москвы](../osrm/README.md) вместо URL задайте
в `.env` `COMPOSE_FILE=compose.yaml:compose.osrm.yaml` и
`STAGING_GRAPH_DIR=/абсолютный/путь/к/каталогу/графа`.
Переменные `STAGING_*` из окружения имеют приоритет перед файлом.

При обновлении кода или ключей выполните `sh deploy.sh` без аргументов.
Ключи сохранятся. `ROUTE_DB_PATH=/state/routes.sqlite3` хранит маршруты
25 минут с момента построения в томе `routes`. Замена контейнера на том же
хосте с этим томом сохраняет progress. Истёкшие записи удаляются при следующем
построении. Для разных хостов потребуется общее серверное хранилище.
Сертификат может выпускаться ещё несколько минут после запуска.
Диагностика: `docker compose ps` и `docker compose logs --tail 50 proxy`.
Остановка: `docker compose down` (сохраняет тома сертификатов).

`sh smoke.sh` проверяет HTTPS, публичный health, отказ без ключа и с неверным
ключом, доступ с первым ключом, границы Москвы и закрытые служебные пути.
Без [индекса OSM](../osrm/README.md) поиск возвращает пустой список,
обратное геокодирование — координаты. В `/v1/health` отключённые источники
отмечены как offline.

Для приёмки на Android задайте в локальном `~/.gradle/gradle.properties`
`navigator.api.baseUrl=https://<домен>/v1/` и `navigator.api.key=<один ключ>`.
На подключённом устройстве с интернетом без `adb reverse` из frontend:

```sh
./gradlew :app:androidApp:connectedDebugAndroidTest \
  '-Pandroid.testInstrumentationRunnerArguments.class=ru.navigator.android.StagingApiSmokeTest#healthEndpointIsReachable,ru.navigator.android.StagingApiSmokeTest#searchEndpointAcceptsApiKey'
```

Убедитесь, что обе проверки выполнены без пропусков.
