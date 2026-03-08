@echo off
setlocal

set SCRIPT_DIR=%~dp0

where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  py "%SCRIPT_DIR%amb82_configurator.py"
  goto :eof
)

where python >nul 2>nul
if %ERRORLEVEL% EQU 0 (
  python "%SCRIPT_DIR%amb82_configurator.py"
  goto :eof
)

echo Python is not installed or not in PATH.
echo Install Python 3 and try again.
pause
