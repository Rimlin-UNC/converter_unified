@echo off
setlocal
cd /d "%~dp0"
py -3.12 -m venv .venv && ".venv\Scripts\python.exe" -m pip install -r requirements-windows.txt && goto success
echo Setup failed. Install Python 3.12 x64 with the Python Launcher and retry.
pause
exit /b 1
:success
echo Setup complete. Run converter.cmd or drop documents onto it.
pause
