@echo off
title BORU - Japanese Speaking Platform Launcher
echo ====================================================================
echo   KHOI DONG HE THONG BORU - NEN TANG LUYEN NOI TIENG NHAT (3 TANG)
echo ====================================================================
echo.

echo [1/3] Dang khoi dong Backend FastAPI (Port 8000)...
start "BORU Backend" cmd /k "cd /d ""%~dp0backend"" && (if exist .\.venv\Scripts\python.exe (.\.venv\Scripts\python.exe main.py) else (python main.py))"

echo [2/3] Dang khoi dong Local AI Companion Server (Port 8001)...
start "BORU AI Server" cmd /k "cd /d ""%~dp0ai_server"" && (if exist ..\backend\.venv\Scripts\python.exe (..\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8001) else (python -m uvicorn app.main:app --host 0.0.0.0 --port 8001))"

echo [3/3] Dang khoi dong Frontend Expo (Port 8081)...
start "BORU Frontend" cmd /k "cd /d ""%~dp0frontend"" && npm run web"

echo.
echo ====================================================================
echo   He thong dang khoi chay tai:
echo   - Frontend Web:   http://localhost:8081
echo   - Backend API:    http://localhost:8000/docs
echo   - AI Companion:   http://localhost:8001/health
echo ====================================================================
echo.
pause
