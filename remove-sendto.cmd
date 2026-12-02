@echo off
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0sendto.ps1" -Remove
set "rc=%ERRORLEVEL%"
pause
exit /b %rc%
