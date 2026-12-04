@echo off
setlocal
cd /d "%~dp0"
docker compose version >nul 2>&1
if errorlevel 1 (
  echo Install Docker Desktop with Compose v2 and start Docker Desktop first.
  pause
  exit /b 1
)
docker compose up -d --build --wait
if errorlevel 1 (
  echo Startup failed. See the Docker message above.
  pause
  exit /b 1
)
start "" "http://127.0.0.1:8788/#accounts"
