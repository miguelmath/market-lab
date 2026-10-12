@echo off
rem Market Lab launcher for Windows. Double-click to start (first run sets everything up).
cd /d "%~dp0"
title Market Lab
echo ==========================================
echo   Market Lab
echo ==========================================

set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=py -3"
if not defined PY (
  python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo.
  echo Python 3.10 or newer was not found.
  echo Install it from https://www.python.org/downloads/
  echo IMPORTANT: tick "Add python.exe to PATH" on the first installer screen.
  echo Then double-click this file again.
  pause
  exit /b 1
)

if not exist ".venv\installed.ok" (
  echo.
  echo First run: setting up ^(this takes 2-5 minutes, only happens once^)...
  if exist ".venv" rmdir /s /q ".venv"
  %PY% -m venv .venv || goto fail
  ".venv\Scripts\python.exe" -m pip install --upgrade pip || goto fail
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto fail
  echo ok> ".venv\installed.ok"
  echo Setup complete.
)

echo.
echo Starting... your browser will open at http://localhost:8501
echo KEEP THIS WINDOW OPEN while you use the app. Close it to stop.
echo.
echo.| ".venv\Scripts\python.exe" -m streamlit run app.py
pause
exit /b 0

:fail
if exist ".venv" rmdir /s /q ".venv"
echo.
echo Setup failed. Take a screenshot of this window and send it to Claude.
pause
exit /b 1
