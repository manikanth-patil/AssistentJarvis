@echo off
taskkill /f /fi "WINDOWTITLE eq *auto-git-sync.bat*" >nul 2>&1
taskkill /f /im cmd.exe /fi "WINDOWTITLE eq *auto-git-sync.bat*" >nul 2>&1
echo Jarvis auto-sync stopped.
