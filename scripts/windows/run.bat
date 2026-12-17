@echo off
rem Запуск API без локального OSRM: поднимает только FastAPI.
setlocal
cd /d "%~dp0..\.."

if "%PORT%"=="" set PORT=18081
if "%HOST%"=="" set HOST=127.0.0.1

if not exist ".venv" python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul
pip install -e . >nul

findstr /b /c:"NAVIGATOR_API_KEYS=." .env >nul 2>&1
if errorlevel 1 if "%NAVIGATOR_API_KEYS%"=="" (
  echo Внимание: NAVIGATOR_API_KEYS не задан ни в .env, ни в окружении.
  echo Все /v1-запросы, кроме /v1/health, будут отвечать 401.
  echo Для локальной проверки: set NAVIGATOR_API_KEYS=local-smoke
)

echo API: http://%HOST%:%PORT%/v1/  (документация: /docs)
echo Демо-стенд при APP_ENV=dev: http://%HOST%:%PORT%/
python -m uvicorn app.main:app --host %HOST% --port %PORT% --no-access-log
