@echo off
:: Installs Jarvis Git Auto-Sync as a Windows Scheduled Task running at logon
schtasks /create /tn "JarvisAutoGitSync" /tr "pythonw D:\kanmani\scripts\git_auto_sync.py" /sc ONLOGON /rl HIGHEST /f
echo Jarvis Auto-Sync scheduled task installed successfully.
pause
