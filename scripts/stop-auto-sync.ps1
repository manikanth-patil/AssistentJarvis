Get-Process powershell -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like "*auto-git-sync.ps1*" } | Stop-Process -Force
Write-Host "Jarvis background auto-sync stopped." -ForegroundColor Yellow
