@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\pythonw.exe" goto :missing
start "" ".venv\Scripts\pythonw.exe" -m src.app
exit /b 0
:missing
echo [ERROR] Virtual environment .venv\Scripts\pythonw.exe not found.
pause
exit /b 1
