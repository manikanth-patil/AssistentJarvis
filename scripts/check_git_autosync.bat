@echo off
schtasks /query /tn "JarvisAutoGitSync"
echo.
tasklist /fi "IMAGENAME eq pythonw.exe"
pause
