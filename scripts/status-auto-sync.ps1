$jobs = Get-Process powershell -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like "*auto-git-sync.ps1*" }
if ($jobs) {
    Write-Host "Jarvis auto-sync is RUNNING." -ForegroundColor Green
} else {
    Write-Host "Jarvis auto-sync is STOPPED." -ForegroundColor Red
}
