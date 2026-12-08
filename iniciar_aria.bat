@echo off
chcp 65001 >nul
set PYTHONUTF8=1
cd /d "%~dp0"
start "" "http://127.0.0.1:8501"
"%LOCALAPPDATA%\Programs\Python\Python312\python.exe" -m uvicorn api:app --host 0.0.0.0 --port 8501
pause
