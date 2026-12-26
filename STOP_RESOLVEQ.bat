@echo off
setlocal
title ResolveQ — Safe Shutdown
set "RQ_ROOT=%~dp0"
if "%RQ_ROOT:~-1%"=="\" set "RQ_ROOT=%RQ_ROOT:~0,-1%"
powershell -NoProfile -ExecutionPolicy Bypass -File "%RQ_ROOT%\scripts\stop_resolveq.ps1" -RootDir "%RQ_ROOT%"
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (
  echo [DONE] Safe shutdown completed.
) else (
  echo [WARN] Shutdown finished with code %RC%.
)
pause
exit /b %RC%
