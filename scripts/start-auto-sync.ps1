Start-Process powershell -ArgumentList "-ExecutionPolicy Bypass -File D:\kanmani\scripts\auto-git-sync.ps1" -WindowStyle Hidden
Write-Host "Jarvis background auto-sync started." -ForegroundColor Green
