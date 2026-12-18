@echo off
title LearnSpeak Backend (FastAPI)
echo ==================================================
echo   Dang khoi dong LearnSpeak Backend (FastAPI)...
echo ==================================================
cd /d "%~dp0"

if exist ".\.venv\Scripts\python.exe" (
    .\.venv\Scripts\python.exe main.py
) else (
    python main.py
)
pause
