@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\smoke_tests_conavre.ps1" %*
exit /b %ERRORLEVEL%