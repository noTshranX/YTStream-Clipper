@echo off
setlocal
cd /d "%~dp0"
set "PATH=%~dp0bin;%PATH%"

if not exist ".venv\Scripts\python.exe" (
  echo Setting up StreamClipper for first run...
  set "PY_CMD="
  py -3 -c "import sys" >nul 2>&1 && set "PY_CMD=py -3"
  if not defined PY_CMD (
    python -c "import sys" >nul 2>&1 && set "PY_CMD=python"
  )
  if not defined PY_CMD if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (
    set "PY_CMD=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
  )
  if not defined PY_CMD (
    echo.
    echo [ERROR] Python 3.10+ was not found on this PC.
    echo Install Python from https://www.python.org/downloads/ ^(check "Add Python to PATH"^)
    echo or run in PowerShell: winget install Python.Python.3.12
    echo.
    pause
    exit /b 1
  )

  echo Creating virtual environment...
  %PY_CMD% -m venv .venv
  if errorlevel 1 (
    echo Failed to create virtual environment.
    pause
    exit /b 1
  )
  call ".venv\Scripts\activate.bat"
  echo Installing required packages ^(first time only^)...
  python -m pip install --upgrade pip
  pip install -r requirements.txt
  if errorlevel 1 (
    echo Failed to install dependencies.
    pause
    exit /b 1
  )
) else (
  call ".venv\Scripts\activate.bat"
)

echo Starting StreamClipper at http://127.0.0.1:8000
start "" "http://127.0.0.1:8000"
python -m uvicorn app:app --host 127.0.0.1 --port 8000
if errorlevel 1 pause
