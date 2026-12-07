@echo off
setlocal
cd /d "%~dp0.."
if not exist "desktop\node_modules\electron\dist\electron.exe" (
  echo Electron is not installed. See the Windows desktop setup in README.md.
  pause
  exit /b 1
)
if not exist "frontend\pilotdeck\dist\index.html" (
  echo Build the desktop frontend with: pnpm run build:desktop
  pause
  exit /b 1
)
start "" "desktop\node_modules\electron\dist\electron.exe" "%CD%\desktop"
