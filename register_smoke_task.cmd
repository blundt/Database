@echo off
set RUN_AT=03:30
set ROTATE=

if /I "%~1"=="rotate" (
  set ROTATE=-RotatePassword
) else if not "%~1"=="" (
  set RUN_AT=%~1
)

if /I "%~2"=="rotate" (
  set ROTATE=-RotatePassword
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\register_smoke_task.ps1" -RunAt "%RUN_AT%" %ROTATE%
exit /b %ERRORLEVEL%