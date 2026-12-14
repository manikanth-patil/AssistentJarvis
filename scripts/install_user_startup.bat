@echo off
set "startupDir=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "pywPath=C:\Users\manik\AppData\Local\Programs\Python\Python314\pythonw.exe"
set "scriptPath=D:\kanmani\scripts\git_auto_sync.py"

echo Set WshShell = CreateObject("WScript.Shell") > "%TEMP%\shortcut.vbs"
echo Set oLink = WshShell.CreateShortcut("%startupDir%\JarvisAutoSync.lnk") >> "%TEMP%\shortcut.vbs"
echo oLink.TargetPath = "%pywPath%" >> "%TEMP%\shortcut.vbs"
echo oLink.Arguments = """%scriptPath%""" >> "%TEMP%\shortcut.vbs"
echo oLink.WorkingDirectory = "D:\kanmani" >> "%TEMP%\shortcut.vbs"
echo oLink.Save >> "%TEMP%\shortcut.vbs"
cscript //nologo "%TEMP%\shortcut.vbs"
del "%TEMP%\shortcut.vbs"
echo User startup shortcut created successfully for Jarvis Auto-Sync!
pause
