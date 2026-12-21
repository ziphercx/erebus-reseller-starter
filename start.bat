@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" goto check_deps
echo [Setup] Creating Python virtual environment...
python -m venv .venv
if errorlevel 1 goto err_python

:check_deps
if exist ".venv\.installed" goto run_app
echo [Setup] Installing required packages (first run only)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto err_pip
echo ok> ".venv\.installed"

:run_app
chcp 65001 >nul
set PYTHONUTF8=1
".venv\Scripts\python.exe" run.py %*
if errorlevel 1 pause
exit /b %errorlevel%

:err_python
echo [Error] Python 3.10+ not found. Please install from https://www.python.org
pause
exit /b 1

:err_pip
echo [Error] Failed to install dependencies. Please check your internet connection.
pause
exit /b 1
