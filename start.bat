@echo off
REM ============================================================
REM  dental_3d_scans_converter - one-click launcher (Windows)
REM  First run: creates a local venv and installs requirements.
REM  Every run: launches the drag-and-drop GUI.
REM ============================================================
setlocal
cd /d "%~dp0"

set "VENV_DIR=.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"

REM --- Pick a Python launcher (prefer the 'py' launcher) ---
set "BOOT_PY="
where py >nul 2>&1 && set "BOOT_PY=py"
if not defined BOOT_PY (
    where python >nul 2>&1 && set "BOOT_PY=python"
)
if not defined BOOT_PY (
    echo [ERROR] Python was not found on this system.
    echo Install Python 3.9+ from https://www.python.org/downloads/ and re-run.
    pause
    exit /b 1
)

REM --- Create the virtual environment on first run ---
if not exist "%VENV_PY%" (
    echo Creating virtual environment in "%VENV_DIR%" ...
    %BOOT_PY% -m venv "%VENV_DIR%"
    if errorlevel 1 (
        echo [ERROR] Failed to create the virtual environment.
        pause
        exit /b 1
    )
    echo Installing dependencies ^(this can take a few minutes^) ...
    "%VENV_PY%" -m pip install --upgrade pip
    "%VENV_PY%" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Failed to install dependencies.
        pause
        exit /b 1
    )
)

REM --- Launch the GUI ---
echo Starting dental_3d_scans_converter ...
"%VENV_PY%" dental_prep_gui.py
if errorlevel 1 (
    echo.
    echo [ERROR] The program exited with an error.
    pause
    exit /b 1
)

endlocal
