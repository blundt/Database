@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\run_smoke_with_log.ps1" %*
exit /b %ERRORLEVEL%