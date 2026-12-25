@echo off
cd /d "%~dp0"
if not exist "runtime\pythonw.exe" (
    echo Runtime not found. Please keep runtime folder beside this file.
    pause
    exit /b 1
)
if not exist "app\run.pyw" (
    echo App files not found.
    pause
    exit /b 1
)
if "%~1"=="" (
    start "" "%~dp0runtime\pythonw.exe" "%~dp0app\run.pyw"
) else (
    start "" "%~dp0runtime\pythonw.exe" "%~dp0app\run.pyw" "%~1"
)
