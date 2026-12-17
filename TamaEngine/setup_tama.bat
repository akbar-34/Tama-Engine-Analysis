@echo off
setlocal
title Tama Engine - setup
cd /d "%~dp0"
echo.
echo   ======================================
echo            TAMA ENGINE  -  setup
echo   ======================================
echo   Everything is installed inside this folder:
echo   %~dp0
echo.

rem keep downloads and caches in this folder (not on C:)
set "PIP_CACHE_DIR=%~dp0.cache\pip"
set "HF_HOME=%~dp0models"

if exist ".venv\Scripts\python.exe" goto have_venv
echo [1/5] Creating a private Python environment...
for %%V in (3.12 3.11 3.13 3.10) do (
    py -%%V -c "import sys" >nul 2>nul && py -%%V -m venv .venv && goto have_venv
)
python -m venv .venv
if errorlevel 1 goto no_python

:have_venv
set "VPY=%~dp0.venv\Scripts\python.exe"
echo [2/5] Updating pip...
"%VPY%" -m pip install --upgrade pip >nul

echo [3/5] Installing the app's packages...
"%VPY%" -m pip install -r requirements.txt
if errorlevel 1 goto fail

echo [4/5] Installing Maia-3 (PyTorch CPU version, a few hundred MB)...
"%VPY%" -m pip install torch --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 goto maia3_failed
"%VPY%" -m pip install https://github.com/CSSLab/maia3/archive/refs/heads/main.zip
if errorlevel 1 goto maia3_failed

echo [5/5] Downloading the Maia-3 model (once)...
"%VPY%" tama_maia3_server.py --download-only
if errorlevel 1 echo     The model download did not finish - it will be retried the first time you use Maia-3.
goto done

:maia3_failed
echo.
echo   Maia-3 could not be installed (see the messages above).
echo   Tama Engine still works - just without the Maia-3 options.
echo   Tip: Maia-3 needs Python 3.10 - 3.13. Install Python 3.12 from python.org and run this again.
goto done

:done
echo.
echo   Setup finished.  Start the app with:  "Start Tama Engine.bat"
echo.
pause
exit /b 0

:no_python
echo.
echo   Python was not found. Install Python 3.12 from https://www.python.org/downloads/
echo   (tick "Add python.exe to PATH" in the installer), then run this file again.
echo.
pause
exit /b 1

:fail
echo.
echo   Something went wrong while installing packages (see above). Check your internet connection
echo   and run this file again.
echo.
pause
exit /b 1
