@echo off
setlocal EnableExtensions
title AI Voice Cloner - First-time Setup
chcp 65001 >nul

cd /d "%~dp0"
set "ROOT=%~dp0"
set "BACKEND=%ROOT%backend"
set "FRONTEND=%ROOT%frontend"
set "PY=%BACKEND%\.venv\Scripts\python.exe"

echo ============================================================
echo  AI Voice Cloner - first-time setup
echo  Requires: Python 3.11+ on PATH, Node.js 20+ (npm) on PATH
echo ============================================================

echo.
echo [1/4] Python environment
if exist "%PY%" goto :have_venv

where python >nul 2>nul
if errorlevel 1 goto :no_python
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if errorlevel 1 goto :old_python

python -m venv "%BACKEND%\.venv"
if errorlevel 1 goto :venv_failed
echo   [ok] venv created: backend\.venv
goto :install_base

:have_venv
echo   [ok] venv already exists: backend\.venv

:install_base
echo.
echo [2/4] Installing base Python dependencies (fastapi, sqlalchemy, ...)
"%PY%" -m pip install --upgrade pip
"%PY%" -m pip install -r "%BACKEND%\requirements.txt"
if errorlevel 1 goto :pip_failed
echo   [ok] base dependencies installed

rem SETUP_FULL=Y/N can be set in advance to skip the interactive prompt.
if /i "%SETUP_FULL%"=="Y" goto :real
if /i "%SETUP_FULL%"=="N" goto :frontend
choice /C YN /M "Install the real-model stack now? PyTorch CUDA, CosyVoice sources and 5.1 GB model = Y / skip for mock-only = N"
if errorlevel 2 goto :frontend
if errorlevel 1 goto :real
goto :frontend

:real
echo.
echo [3/4] Installing the real-model stack (this can take a while)
"%PY%" -c "import torch" >nul 2>nul
if not errorlevel 1 goto :torch_ok
echo   --- Installing PyTorch 2.3.1 + cu121 (download about 2.5 GB) ...
"%PY%" -m pip install torch==2.3.1 torchaudio==2.3.1 --index-url https://download.pytorch.org/whl/cu121
if errorlevel 1 goto :torch_failed
:torch_ok
echo   [ok] PyTorch available

echo   --- Installing CosyVoice inference dependencies ...
"%PY%" -m pip install -r "%BACKEND%\requirements-cosyvoice.txt"
if errorlevel 1 goto :cosy_failed

if exist "%ROOT%third_party\CosyVoice\cosyvoice\cli\cosyvoice.py" goto :source_ok
echo   --- Fetching CosyVoice sources ...
"%PY%" "%BACKEND%\scripts\fetch_cosyvoice.py"
if errorlevel 1 goto :source_failed
:source_ok
echo   [ok] CosyVoice sources present

echo   --- Checking CosyVoice 3 model files ...
"%PY%" "%BACKEND%\scripts\download_models.py" --check >nul 2>&1
if not errorlevel 1 goto :model_ok
echo   --- Downloading CosyVoice 3 model (about 5.1 GB, resumable) ...
"%PY%" "%BACKEND%\scripts\download_models.py"
if errorlevel 1 goto :model_failed
:model_ok
echo   [ok] model files present
echo   [note] ASR model (faster-whisper) is downloaded on first custom-voice clone.
goto :frontend

:frontend
echo.
if /i "%SETUP_FULL%"=="N" echo   [note] Real-model stack skipped. start-mock.bat is ready; re-run setup.bat and choose Y to enable start.bat.
echo [4/4] Building the frontend
where npm >nul 2>nul
if errorlevel 1 goto :no_node
pushd "%FRONTEND%"
if exist "node_modules" goto :npm_build
echo   --- Installing frontend dependencies ...
call npm ci --no-audit --no-fund
if not errorlevel 1 goto :npm_build
echo   [warn] npm ci failed, falling back to npm install ...
call npm install --no-audit --no-fund
if errorlevel 1 goto :npm_install_failed
:npm_build
echo   --- Building frontend (vite build) ...
call npm run build
if errorlevel 1 goto :build_failed
popd
echo   [ok] frontend built: frontend\dist

echo.
echo ============================================================
echo  Setup complete.
echo    start.bat       = real CosyVoice 3 model mode (port 8000)
echo    start-mock.bat  = mock test-tone mode, fast start
echo  Tip: if pip is slow, set PIP_INDEX_URL before running setup, e.g.
echo       set PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
echo ============================================================
echo.
pause
exit /b 0

rem ------------------------------------------------------------------ errors
:no_python
echo [ERROR] Python not found on PATH. Install Python 3.11 x64 and enable "Add python.exe to PATH".
echo         https://www.python.org/downloads/
goto :fail
:old_python
echo [ERROR] Python 3.11 or newer is required.
goto :fail
:venv_failed
echo [ERROR] Failed to create backend\.venv
goto :fail
:pip_failed
echo [ERROR] Failed to install backend\requirements.txt
goto :fail
:torch_failed
echo [ERROR] Failed to install PyTorch. Check your network; for CPU-only machines choose N for the real-model stack.
goto :fail
:cosy_failed
echo [ERROR] Failed to install backend\requirements-cosyvoice.txt
goto :fail
:source_failed
echo [ERROR] Failed to fetch CosyVoice sources. Run manually: backend\.venv\Scripts\python.exe backend\scripts\fetch_cosyvoice.py
goto :fail
:model_failed
echo [ERROR] Failed to download CosyVoice 3 model. Re-run setup.bat (download is resumable).
goto :fail
:no_node
echo [ERROR] Node.js / npm not found on PATH. Install Node.js 20 LTS first: https://nodejs.org/
goto :fail
:npm_install_failed
popd
echo [ERROR] Failed to install frontend dependencies. Check your npm registry / network.
goto :fail
:build_failed
popd
echo [ERROR] Frontend build failed. Run "npm run build" in frontend to see the error.
goto :fail

:fail
echo.
pause
exit /b 1
