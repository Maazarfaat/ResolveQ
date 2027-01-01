@echo off
setlocal
title ResolveQ — Public Hosting (Protected Mode + Cloudflare Tunnel)
set "RQ_ROOT=%~dp0"
if "%RQ_ROOT:~-1%"=="\" set "RQ_ROOT=%RQ_ROOT:~0,-1%"
powershell -NoProfile -ExecutionPolicy Bypass -File "%RQ_ROOT%\scripts\start_resolveq_public.ps1" -RootDir "%RQ_ROOT%" %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo.
  echo [ERROR] Public startup exited with code %RC%.
  pause
)
exit /b %RC%
