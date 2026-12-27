@echo off
setlocal
set "check=%LOCALAPPDATA%\QDeck\KeyboardCheck"
if not exist "%check%" mkdir "%check%"
if not exist "%check%" exit /b 1
set "APPDATA=%check%"
set "LOCALAPPDATA=%check%"
start "" "%~dp0QDeck.exe" --keyboard-check --config "%check%\check.json"
