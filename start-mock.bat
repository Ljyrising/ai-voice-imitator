@echo off
setlocal
title AI Voice Cloner - Mock Mode (test tones)
chcp 65001 >nul

cd /d "%~dp0backend"
if errorlevel 1 (
  echo [ERROR] Cannot enter backend folder.
  pause
  exit /b 1
)

set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" goto :need_setup
"%PY%" -c "import fastapi, uvicorn" >nul 2>nul
if errorlevel 1 goto :need_setup
if not exist "..\frontend\dist\index.html" goto :need_setup

set "TTS_PROVIDER=mock"
set "TASK_BACKEND=inline"
set "NO_PROXY=127.0.0.1,localhost"
set "no_proxy=127.0.0.1,localhost"
set "PYTHONUTF8=1"

echo ============================================================
echo  AI Voice Cloner - Mock mode (test tones, NOT real voices)
echo  URL: http://127.0.0.1:8000
echo  Keep this window open while using the app.
echo  Press Ctrl+C to stop the server.
echo ============================================================
echo.

start "" /b cmd /c "ping -n 4 127.0.0.1 >nul & start http://127.0.0.1:8000"

"%PY%" -m uvicorn app.main:app --host 127.0.0.1 --port 8000

echo.
echo Server stopped.
pause
exit /b 0

:need_setup
echo [ERROR] First-time setup is not finished.
echo         Missing Python venv, dependencies, or frontend build.
echo         Double-click setup.bat in the project root first.
echo.
pause
exit /b 1
