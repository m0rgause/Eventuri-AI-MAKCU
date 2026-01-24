@echo off
echo ============================================================
echo   EVENTURI-AI Web Remote Control Server
echo ============================================================
echo.

cd /d "%~dp0"

REM Check if venv exists
if not exist "venv\Scripts\activate.bat" (
    echo [ERROR] Virtual environment not found!
    echo Please run install_setup_cuda.bat or install_setup_directml.bat first.
    pause
    exit /b 1
)

REM Activate virtual environment
call venv\Scripts\activate

REM Check if FastAPI is installed
python -c "import fastapi" 2>nul
if errorlevel 1 (
    echo [INFO] Installing FastAPI and dependencies...
    pip install fastapi uvicorn websockets
)

REM Run the web server
cd src
echo.
echo Starting web server...
echo.
python web_server.py

pause
