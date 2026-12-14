@echo off
schtasks /delete /tn "JarvisAutoGitSync" /f
echo Jarvis Auto-Sync scheduled task removed.
pause
