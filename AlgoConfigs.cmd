@echo off
rem Starts the Algo server configs window. Works from a shared folder: double-click it.
rem The tool address and config folder are saved in settings.json next to this file, for everybody.
rem Each user's browser login is kept in %LOCALAPPDATA%\AlgoConfigTool.
setlocal
title Algo server configs
set "APP=%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"

set "PY="
set "PYW="
python -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=python"
if not defined PY (
    py -3 -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
    echo Python 3 was not found on this computer.
    echo Install Python 3, then start this file again.
    pause
    exit /b 1
)

%PY% -c "import tkinter" >nul 2>nul
if errorlevel 1 (
    echo This Python has no tkinter, which the window needs.
    pause
    exit /b 1
)

%PY% -c "import playwright" >nul 2>nul
if errorlevel 1 (
    echo The "playwright" package is needed and is not installed for your user.
    choice /c YN /m "Install it now"
    if errorlevel 2 exit /b 1
    %PY% -m pip install --user playwright
    if errorlevel 1 (
        echo.
        echo The installation failed. Ask for the playwright package to be installed, then start this file again.
        pause
        exit /b 1
    )
)

rem Start without a console window when possible.
if "%PY%"=="python" (
    pythonw -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PYW=pythonw"
) else (
    pyw -3 -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PYW=pyw -3"
)
if defined PYW (
    start "" %PYW% "%APP%config_gui.py"
) else (
    %PY% "%APP%config_gui.py"
    if errorlevel 1 pause
)
