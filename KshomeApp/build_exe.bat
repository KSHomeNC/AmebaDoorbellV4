@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
cd /d "%SCRIPT_DIR%"

set "PYTHON_EXE=%SCRIPT_DIR%.venv\Scripts\python.exe"
set "BOOTSTRAP_PYTHON="

if not exist "%PYTHON_EXE%" (
    where py >nul 2>nul
    if %ERRORLEVEL% EQU 0 (
        set "BOOTSTRAP_PYTHON=py"
    )

    if "%BOOTSTRAP_PYTHON%"=="" (
        where python >nul 2>nul
        if %ERRORLEVEL% EQU 0 (
            set "BOOTSTRAP_PYTHON=python"
        )
    )

    if "%BOOTSTRAP_PYTHON%"=="" (
        echo [ERROR] Python is not installed or not in PATH.
        echo [INFO] Install Python 3.10+ and retry.
        exit /b 1
    )

    echo [INFO] .venv not found. Creating virtual environment...
    %BOOTSTRAP_PYTHON% -m venv "%SCRIPT_DIR%.venv"
    if errorlevel 1 (
        echo [ERROR] Failed to create .venv.
        exit /b 1
    )
)

echo [1/3] Installing/updating build dependencies...
"%PYTHON_EXE%" -m pip install --upgrade pyinstaller pillow numpy opencv-python paho-mqtt
if errorlevel 1 (
    echo [ERROR] Dependency installation failed.
    exit /b 1
)

echo [2/3] Building single-file executable...
"%PYTHON_EXE%" -m PyInstaller --noconfirm --clean --onefile --windowed --name amb82_configurator amb82_configurator.py --hidden-import=paho.mqtt.client --hidden-import=cv2 --hidden-import=numpy
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed.
    exit /b 1
)

echo [3/3] Verifying output...
if not exist "dist\amb82_configurator.exe" (
    echo [ERROR] Build finished but output file is missing.
    exit /b 1
)

echo [OK] Build complete:
echo      %CD%\dist\amb82_configurator.exe
exit /b 0
