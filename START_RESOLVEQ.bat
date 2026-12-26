@echo off
setlocal
title ResolveQ — Startup
set "RQ_ROOT=%~dp0"
if "%RQ_ROOT:~-1%"=="\" set "RQ_ROOT=%RQ_ROOT:~0,-1%"
powershell -NoProfile -ExecutionPolicy Bypass -File "%RQ_ROOT%\scripts\start_resolveq.ps1" -RootDir "%RQ_ROOT%"
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [ERROR] ResolveQ startup exited with code %RC%.
  pause
)
exit /b %RC%
