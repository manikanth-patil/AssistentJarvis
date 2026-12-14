@echo off
cd /d D:\kanmani
echo Starting Jarvis Auto-Git-Sync batch watcher...
:loop
timeout /t 5 /nobreak >nul
git status --porcelain >nul 2>&1
git status --porcelain | findstr /v "app\build" >nul
if errorlevel 1 goto loop

echo Changes detected. Committing and pushing to origin master...
git add -A
git commit -m "Auto-update Jarvis: %date% %time%"
git push origin master
goto loop
