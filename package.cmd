@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" package_release.py
    goto done
)
where python >nul 2>nul
if not errorlevel 1 (
    python package_release.py
    goto done
)
where py >nul 2>nul
if not errorlevel 1 (
    py -3 package_release.py
    goto done
)
echo Python 3 is required. Install Python and try again.
exit /b 1

:done
set "result=%errorlevel%"
if not "%result%"=="0" echo Packaging failed. See the error above.
pause
exit /b %result%
