@echo off
cd /d "%~dp0"

set "OSRM_DIR=C:\osrm-data"
set "OSRM_FILE=/data/south-fed-district-latest.osrm"

echo [1/3] Checking Docker and OSRM...
docker start osrm-sochi >nul 2>&1
if errorlevel 1 (
  if exist "%OSRM_DIR%" (
    docker run -d --name osrm-sochi -p 5000:5000 -v "%OSRM_DIR%:/data" osrm/osrm-backend osrm-routed --algorithm mld %OSRM_FILE%
  ) else (
    echo OSRM folder not found, running backend with fallback routes...
  )
)

echo [2/3] Activating venv and installing dependencies...
if not exist ".venv" (
  python -m venv .venv
)
call .venv\Scripts\activate.bat
pip install -e . >nul

echo [3/3] Starting FastAPI server on http://localhost:8080 ...
uvicorn app.main:app --reload --host 0.0.0.0 --port 8080