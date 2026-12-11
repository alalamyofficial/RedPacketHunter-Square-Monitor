@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo First install requirements using the README instructions.
  pause
  exit /b 1
)
set "WORKER_INGEST_URL=https://redpacket-hunter-ai.theories619.workers.dev/ingest/square"
set /p "WORKER_INGEST_SECRET=Paste your Worker ingest secret (input is visible): "
if "%WORKER_INGEST_SECRET%"=="" (
  echo Missing secret.
  pause
  exit /b 1
)
set "SQUARE_MANUAL_CHALLENGE=1"
set "SQUARE_SCAN_INTERVAL_SECONDS=90"
start "RedPacket Hunter Monitor" /min cmd /k "cd /d ""%~dp0"" && call .venv\Scripts\activate.bat && py monitor.py"
exit /b 0
