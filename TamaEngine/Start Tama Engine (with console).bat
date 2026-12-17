@echo off
rem Same as "Start Tama Engine.bat", but keeps a console open so you can see any error messages.
cd /d "%~dp0"
set "HF_HOME=%~dp0models"
".venv\Scripts\python.exe" tama_engine.py
echo.
pause
