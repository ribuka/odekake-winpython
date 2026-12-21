@echo off
rem Opens the window (python -m odekake --gui) without keeping a console open.
rem Errors before Python starts stay in this console; later ones are shown in a message box.
uv sync --project "%~dp0." --no-dev --quiet
if errorlevel 1 goto fail
where uvw >nul 2>nul
if errorlevel 1 goto no_uvw
start "" uvw run --project "%~dp0." --no-dev --no-sync pythonw -m odekake --gui %*
exit /b 0

:no_uvw
rem With UV_PROJECT_ENVIRONMENT, uv sync used another environment, so .venv may be missing or stale.
if defined UV_PROJECT_ENVIRONMENT goto no_pythonw
if not exist "%~dp0.venv\Scripts\pythonw.exe" goto no_pythonw
start "" "%~dp0.venv\Scripts\pythonw.exe" -m odekake --gui %*
exit /b 0

:no_pythonw
echo uvw was not found, and .venv\Scripts\pythonw.exe cannot be used (UV_PROJECT_ENVIRONMENT is set or the file is missing).
echo Use build-offline.bat, or install uv so that uvw is on PATH.

:fail
pause
exit /b 1
