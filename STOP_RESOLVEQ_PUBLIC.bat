@echo off
setlocal
title ResolveQ — Stop Public Hosting
set "RQ_ROOT=%~dp0"
if "%RQ_ROOT:~-1%"=="\" set "RQ_ROOT=%RQ_ROOT:~0,-1%"
powershell -NoProfile -ExecutionPolicy Bypass -File "%RQ_ROOT%\scripts\stop_resolveq_public.ps1" -RootDir "%RQ_ROOT%"
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
