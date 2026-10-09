@echo off
setlocal
cd /d "%~dp0"
set PYTHONPATH=%CD%\src
set PETROL_STATION_PORT=8080
if not exist ".conda\python.exe" (
  echo Missing .conda environment. Run:
  echo D:\Work\Miniconda3\Scripts\conda.exe create -p .\.conda python=3.11 pip -y
  echo .\.conda\python.exe -m pip install -r requirements.txt
  pause
  exit /b 1
)
start "" http://127.0.0.1:8080
".conda\python.exe" run_server.py
endlocal
