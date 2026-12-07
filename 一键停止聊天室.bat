@echo off
chcp 65001 >nul
cd /d "C:\Users\Administrator\WorkBuddy\2026-12-07-10-05-50\chatroom"
"C:\Users\Administrator\.workbuddy\binaries\python\versions\3.13.12\python.exe" scripts\start_all.py --stop
echo.
pause
