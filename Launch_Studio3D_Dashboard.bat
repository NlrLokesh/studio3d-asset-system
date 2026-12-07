@echo off
title Studio3D Production Control Dashboard
cd /d "%~dp0"
echo Starting Studio3D Control Dashboard on http://127.0.0.1:8765 ...
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8765"
".venv\Scripts\studio3d.exe" dashboard --host 127.0.0.1 --port 8765
pause
