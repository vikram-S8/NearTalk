
@echo off
title NearTalk - One Click Launcher
color 0A

echo.
echo  ==========================================
echo             NEARTALK MESSENGER
echo  ==========================================
echo.
echo  Starting NearTalk...
echo.

:: Move to the folder containing this BAT file
cd /d "%~dp0"

:: Find existing virtual environment
set "VENV="

if exist "%~dp0.venv\Scripts\python.exe" (
    set "VENV=%~dp0.venv"
)

if not defined VENV (
    if exist "%~dp0..\.venv\Scripts\python.exe" (
        set "VENV=%~dp0..\.venv"
    )
)

:: Create virtual environment if missing
if not defined VENV (
    echo [1/5] Creating Python environment...

    py -3.11 -m venv "%~dp0.venv"

    if errorlevel 1 (
        echo.
        echo ERROR: Python 3.11 was not found.
        echo Install Python 3.11 and try again.
        pause
        exit /b 1
    )

    set "VENV=%~dp0.venv"
)

set "PYTHON=%VENV%\Scripts\python.exe"

:: Check Python
echo [2/5] Checking Python...

"%PYTHON%" --version

if errorlevel 1 (
    echo ERROR: Python environment unavailable.
    pause
    exit /b 1
)

:: Install dependencies
echo.
echo [3/5] Checking dependencies...

if not exist "%~dp0requirements.txt" (
    echo ERROR: requirements.txt not found.
    pause
    exit /b 1
)

"%PYTHON%" -m pip install -r requirements.txt

if errorlevel 1 (
    echo.
    echo ERROR: Dependency installation failed.
    echo Check your internet connection.
    pause
    exit /b 1
)

:: Check server port
echo.
echo [4/5] Starting NearTalk server...

netstat -ano | findstr /R /C:":8000 .*LISTENING" >nul

if not errorlevel 1 (
    echo.
    echo Port 8000 is already in use.
    echo Close the existing NearTalk server first.
    pause
    exit /b 1
)

:: Start server in a separate window
start "NearTalk Server" cmd /k ""%PYTHON%" -m uvicorn main:app --host 0.0.0.0 --port 8000 --ws websockets"

:: Wait for server initialization
timeout /t 4 /nobreak >nul

:: Open application
echo.
echo [5/5] Opening NearTalk...

start "" "http://localhost:8000"

echo.
echo  ==========================================
echo           NEARTALK IS STARTING!
echo  ==========================================
echo.
echo  Local address: http://localhost:8000
echo.
echo  Share your Wi-Fi IP address with your friend.
echo  Keep the NearTalk Server window open.
echo.
echo  You can close this launcher window.
echo.
pause
