@echo off
setlocal
set "demo=%TEMP%\QDeck-KeyboardDemo-%RANDOM%-%RANDOM%"
mkdir "%demo%" || exit /b 1
set "APPDATA=%demo%"
set "LOCALAPPDATA=%demo%"
start "" "%~dp0QDeck.exe" --keyboard-demo --config "%demo%\demo.json"
