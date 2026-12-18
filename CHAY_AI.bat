@echo off
title BORU LOCAL AI
cd /d "%~dp0"

echo ========================================================
echo           BORU LOCAL AI LAUNCHER
echo ========================================================
echo.

if exist "backend\.venv\Scripts\python.exe" (
    "backend\.venv\Scripts\python.exe" run_ai.py
) else (
    python run_ai.py
)

if %errorlevel% neq 0 (
    echo.
    echo [ERROR] Co loi xay ra khi khoi chay!
    pause
)
