@echo off
title Reseed Database
echo ========================================================
echo   LÀM MỚI VÀ KHỞI TẠO LẠI CƠ SỞ DỮ LIỆU LEARNSPEAK AI
echo ========================================================
cd /d "%~dp0"
if exist "data\learn_speak.db" (
    echo [1/2] Đang xóa cơ sở dữ liệu cũ để cập nhật mới...
    del /f /q "data\learn_speak.db"
)
echo [2/2] Đang tạo bảng và nạp dữ liệu chuẩn mới nhất...
.\.venv\Scripts\python.exe app\core\seed_data.py
echo.
echo ========================================================
echo   Cơ sở dữ liệu SQLite đã được kết nối và nạp mới 100%!
echo ========================================================
pause

