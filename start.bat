@echo off
setlocal
title AI Voice Cloner - Real Model (CosyVoice 3)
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

"%PY%" -c "import torch, torchaudio" >nul 2>nul
if errorlevel 1 goto :need_real_stack

if not exist "..\third_party\CosyVoice\cosyvoice\cli\cosyvoice.py" (
  echo [ERROR] CosyVoice source not found at third_party\CosyVoice
  echo Two options:
  echo   1. Double-click setup.bat and choose Y, or
  echo   2. Run from backend: .venv\Scripts\python.exe scripts\fetch_cosyvoice.py
  pause
  exit /b 1
)

if not exist "data\models\Fun-CosyVoice3-0.5B-2512\llm.pt" (
  echo [ERROR] Model files not found at backend\data\models\Fun-CosyVoice3-0.5B-2512
  echo Two options:
  echo   1. Double-click setup.bat and choose Y, or
  echo   2. Run from backend: .venv\Scripts\python.exe scripts\download_models.py
  pause
  exit /b 1
)

set "TTS_PROVIDER=cosyvoice3"
set "TASK_BACKEND=inline"
set "COSYVOICE_REPO_DIR=third_party/CosyVoice"
set "COSYVOICE_MODEL_DIR=backend/data/models/Fun-CosyVoice3-0.5B-2512"
set "COSYVOICE_FP16=true"
set "NO_PROXY=127.0.0.1,localhost"
set "no_proxy=127.0.0.1,localhost"
set "PYTHONUTF8=1"

echo ============================================================
echo  AI Voice Cloner - Real model mode (CosyVoice 3)
echo  URL: http://127.0.0.1:8000
echo  Keep this window open while using the app.
echo  Press Ctrl+C to stop the server.
echo ============================================================
echo.

rem Open the browser about 5 seconds later, after the server is ready.
start "" /b cmd /c "ping -n 6 127.0.0.1 >nul & start http://127.0.0.1:8000"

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

:need_real_stack
echo [ERROR] The real-model stack is not installed: PyTorch / CosyVoice deps missing.
echo         Double-click setup.bat, choose Y, and wait for it to finish.
echo         Or use start-mock.bat to try the UI in mock mode first.
echo.
pause
exit /b 1
