@echo off
setlocal
cd /d "%~dp0"
where node.exe >nul 2>nul
if errorlevel 1 goto needsnode
where npm.cmd >nul 2>nul
if errorlevel 1 goto needsnode
if not exist ".work\temp" mkdir ".work\temp"
set "TEMP=%CD%\.work\temp"
set "TMP=%TEMP%"
if exist "node_modules\vite\bin\vite.js" goto launch
call npm.cmd ci --no-update-notifier
if errorlevel 1 goto failed
:launch
call npm.cmd run dev -- --open
if errorlevel 1 goto failed
exit /b 0
:needsnode
echo Please install Node.js 22.12 or later and run this launcher again.
:failed
pause
exit /b 1
