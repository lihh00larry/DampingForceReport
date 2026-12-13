@echo off
setlocal
rem Damping-force local decrypt agent startup script
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0agent.ps1" %*
if errorlevel 1 (
  echo.
  echo Local decrypt agent failed to start. Press any key to exit...
  pause >nul
)
endlocal
