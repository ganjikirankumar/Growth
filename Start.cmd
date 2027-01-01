@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto install
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -m venv .venv
) else (
    python -m venv .venv
)
if errorlevel 1 goto fail
:install
set "engine=.venv\Scripts\python.exe"
fc /b requirements.txt .venv\installed.txt >nul 2>nul
if not errorlevel 1 goto run
"%engine%" -m pip install -r requirements.txt
if errorlevel 1 goto fail
copy /y requirements.txt .venv\installed.txt >nul
:run
"%engine%" -m flask --app app init
if errorlevel 1 goto fail
if /I "%~1"=="owner" (
    "%engine%" -m flask --app app owner
    pause
    exit /b
)
set "GROWTH_OPEN=1"
"%engine%" app.py
pause
exit /b
:fail
echo Setup failed. Check Python 3.12 or newer, internet access and README.md.
pause
exit /b 1
