@echo off
setlocal

cd /d "%~dp0"

echo Cleaning PyInstaller artifacts...

if exist "build" (
    rmdir /s /q "build"
    echo - removed build\
) else (
    echo - build\ not found
)

if exist "dist" (
    rmdir /s /q "dist"
    echo - removed dist\
) else (
    echo - dist\ not found
)

if exist "amb82_configurator.spec" (
    del /q "amb82_configurator.spec"
    echo - removed amb82_configurator.spec
) else (
    echo - amb82_configurator.spec not found
)

echo Done.
exit /b 0
