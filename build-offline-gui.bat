@echo off
rem Opens the window (python -m odekake --gui) without keeping a console open.
rem Errors before Python starts stay in this console; later ones are shown in a message box.
uv sync --project "%~dp0." --no-dev --quiet
if errorlevel 1 goto fail
where uvw >nul 2>nul
if errorlevel 1 (
    echo uvw was not found. It comes with uv; install uv so that uvw is on PATH.
    goto fail
)
start "" uvw run --project "%~dp0." --no-dev --no-sync pythonw -m odekake --gui %*
exit /b 0

:fail
pause
exit /b 1
