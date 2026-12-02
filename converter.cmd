@echo off
setlocal
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Run setup.cmd first.
  pause
  exit /b 1
)
set "PATH=%~dp0.venv\Scripts;%PATH%"
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0run_converter.ps1" %*
exit /b %ERRORLEVEL%
