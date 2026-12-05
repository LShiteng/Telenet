@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" goto :missing
".venv\Scripts\python.exe" -m src.app
pause
exit /b 0
:missing
echo [ERROR] Virtual environment .venv\Scripts\python.exe not found.
pause
exit /b 1
