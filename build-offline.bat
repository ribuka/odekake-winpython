@echo off
uv run --project "%~dp0." --no-dev python -m odekake %*
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
