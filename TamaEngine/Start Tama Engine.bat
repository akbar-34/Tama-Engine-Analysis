@echo off
cd /d "%~dp0"
set "HF_HOME=%~dp0models"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Tama Engine is not installed yet - running the setup first...
    call setup_tama.bat
)
start "" ".venv\Scripts\pythonw.exe" tama_engine.py
