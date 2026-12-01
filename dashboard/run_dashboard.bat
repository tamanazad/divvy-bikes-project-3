@echo off
REM Divvy dashboard launcher (Windows) - double-click this file.
setlocal
cd /d "%~dp0\.."
if not exist "data\divvy_daily_merged.csv" (
  echo ERROR: could not find data\divvy_daily_merged.csv
  echo Put the dashboard folder inside your divvy-bikes-project-3 clone.
  pause & exit /b 1
)
if not exist ".venv" (
  echo Creating .venv ...
  py -m venv .venv || python -m venv .venv
)
call .venv\Scripts\activate.bat
python -c "import streamlit" 2>nul || (
  echo Installing dependencies, one-off ...
  python -m pip install --quiet --upgrade pip
  python -m pip install --quiet -r dashboard\requirements.txt
)
echo Starting on http://localhost:8501  -  press Ctrl-C to stop.
streamlit run dashboard\app.py
