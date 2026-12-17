@echo off
rem Запуск локального OSRM в Docker (если он доступен) и API поверх него.
setlocal EnableDelayedExpansion
cd /d "%~dp0..\.."

if "%PORT%"=="" set PORT=18081
if "%HOST%"=="" set HOST=127.0.0.1
if "%OSRM_CONTAINER%"=="" set OSRM_CONTAINER=osrm-navigator
if "%OSRM_DIR%"=="" set OSRM_DIR=%USERPROFILE%\osrm-data
if "%OSRM_GRAPH%"=="" set OSRM_GRAPH=/data/south-fed-district-latest.osrm

echo [1/3] Проверяю Docker и локальный OSRM...
set OSRM_READY=0
where docker >nul 2>&1
if errorlevel 1 (
  echo Docker недоступен.
) else (
  docker info >nul 2>&1
  if errorlevel 1 (
    echo Docker Desktop не запущен.
  ) else (
    docker inspect %OSRM_CONTAINER% >nul 2>&1
    if errorlevel 1 (
      if exist "%OSRM_DIR%" (
        docker run -d --name %OSRM_CONTAINER% -p 5000:5000 -v "%OSRM_DIR%:/data" osrm/osrm-backend osrm-routed --algorithm mld %OSRM_GRAPH% >nul 2>&1
        if errorlevel 1 (echo Не удалось создать контейнер %OSRM_CONTAINER%.) else (echo Контейнер %OSRM_CONTAINER% создан.)
      ) else (
        echo Каталог %OSRM_DIR% не найден.
      )
    ) else (
      docker start %OSRM_CONTAINER% >nul 2>&1
      if errorlevel 1 (echo Не удалось запустить контейнер %OSRM_CONTAINER%.) else (echo Контейнер %OSRM_CONTAINER% запущен.)
    )
  )
)

docker ps --format "{{.Names}}" 2>nul | findstr /x "%OSRM_CONTAINER%" >nul 2>&1
if not errorlevel 1 (
  set OSRM_READY=1
  if "%OSRM_BASE_URL%"=="" set OSRM_BASE_URL=http://127.0.0.1:5000
) else (
  echo Локальный OSRM не запущен: используется OSRM_BASE_URL из .env,
  echo демо-пробки строятся по запасной геометрии, /v1/routes вернёт 503,
  echo если внешний OSRM тоже недоступен.
)

echo [2/3] Ставлю зависимости...
if not exist ".venv" python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul
pip install -e . >nul

findstr /b /c:"NAVIGATOR_API_KEYS=." .env >nul 2>&1
if errorlevel 1 if "%NAVIGATOR_API_KEYS%"=="" (
  echo Внимание: NAVIGATOR_API_KEYS не задан ни в .env, ни в окружении.
  echo Все /v1-запросы, кроме /v1/health, будут отвечать 401.
)

echo [3/3] FastAPI: http://%HOST%:%PORT%/v1/  (документация: /docs)
python -m uvicorn app.main:app --host %HOST% --port %PORT% --no-access-log
