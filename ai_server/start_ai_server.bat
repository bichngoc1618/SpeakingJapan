@echo off
chcp 65001 >nul
title BORU LOCAL AI - KHỞI CHẠY TỰ ĐỘNG (1-CLICK)

echo ================================================================
echo           BORU AI COMPANION - TRỢ LÝ LOCAL AI 1-CLICK
echo ================================================================
echo.

cd /d "%~dp0"

REM 1. Định vị đường dẫn Ollama
set "OLLAMA_EXE="
if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" (
    set "OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
) else (
    where ollama >nul 2>&1
    if %errorlevel% equ 0 (
        set "OLLAMA_EXE=ollama"
    )
)

if "%OLLAMA_EXE%"=="" (
    echo [LỖI] Không tìm thấy Ollama trên máy tính!
    echo Vui lòng tải và cài đặt Ollama tại: https://ollama.com/download
    echo Sau khi cài đặt xong, hãy nhấp đúp lại file này.
    echo.
    pause
    exit /b 1
)

REM 2. Đảm bảo Ollama Service đang chạy
echo [1/3] Đang kiểm tra dịch vụ Ollama...
curl -s http://127.0.0.1:11434/api/tags >nul 2>&1
if %errorlevel% neq 0 (
    echo       Ollama chưa bật, đang tự động khởi động Ollama ngầm...
    if exist "%LOCALAPPDATA%\Programs\Ollama\ollama app.exe" (
        start "" "%LOCALAPPDATA%\Programs\Ollama\ollama app.exe"
    ) else (
        start "" "%OLLAMA_EXE%" serve
    )
    timeout /t 3 /nobreak >nul
)
echo       -> Dịch vụ Ollama đã sẵn sàng!

REM 3. Kiểm tra và tự động tải Model qwen3:4b nếu chưa có
echo.
echo [2/3] Đang kiểm tra mô hình AI qwen3:4b...
"%OLLAMA_EXE%" list | findstr /i "qwen3:4b" >nul 2>&1
if %errorlevel% neq 0 (
    echo       Mô hình 'qwen3:4b' chưa có trong máy.
    echo       Hệ thống đang tự động tải mô hình (khoảng 2.5GB)...
    echo       (Chỉ cần tải một lần duy nhất, bạn chỉ việc ngồi đợi xong!)
    echo ----------------------------------------------------------------
    "%OLLAMA_EXE%" pull qwen3:4b
    echo ----------------------------------------------------------------
    echo       -> Đã tải xong mô hình qwen3:4b thành công!
) else (
    echo       -> Mô hình qwen3:4b đã có sẵn trong máy!
)

REM 4. Khởi động AI Server (Port 8001)
echo.
echo [3/3] Đang khởi chạy BORU AI Server (Port 8001)...
set "PYTHON_EXE="
if exist "..\backend\.venv\Scripts\python.exe" (
    set "PYTHON_EXE=..\backend\.venv\Scripts\python.exe"
) else if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    set "PYTHON_EXE=python"
)

echo.
echo ================================================================
echo   BORU AI SERVER ĐANG CHẠY CỤC BỘ:
echo   - Địa chỉ máy tính:    http://localhost:8001
echo   - Kiểm tra trạng thái: http://localhost:8001/health
echo   - Swagger API Docs:    http://localhost:8001/docs
echo.
echo   * Giữ cửa sổ này mở trong khi sử dụng ứng dụng BORU trên iPhone.
echo   * Nhấn Ctrl + C để dừng server khi không dùng nữa.
echo ================================================================
echo.

%PYTHON_EXE% -m uvicorn app.main:app --host 0.0.0.0 --port 8001 --reload
pause
