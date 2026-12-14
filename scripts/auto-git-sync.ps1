$repoPath = "D:\kanmani"
Set-Location $repoPath

Write-Host "Starting Jarvis Auto-Git-Sync watcher on $repoPath..." -ForegroundColor Cyan

$watcher = New-Object System.IO.FileSystemWatcher
$watcher.Path = $repoPath
$watcher.IncludeSubdirectories = $true
$watcher.EnableRaisingEvents = $true
$watcher.Filters.Add("*.kt")
$watcher.Filters.Add("*.kts")
$watcher.Filters.Add("*.xml")
$watcher.Filters.Add("*.json")
$watcher.Filters.Add("*.md")
$watcher.Filters.Add("*.properties")

$action = {
    param($sender, $event)
    $path = $event.FullPath
    if ($path -like "*\.git*" -or $path -like "*\app\build\*") { return }

    Write-Host "Change detected: $path. Waiting 4s..." -ForegroundColor Yellow
    Start-Sleep -Seconds 4

    Set-Location "D:\kanmani"
    $status = git status --porcelain
    if ($status) {
        Write-Host "Staging and pushing changes to GitHub..." -ForegroundColor Green
        git add -A
        $dateStr = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
        git commit -m "Auto-update Jarvis: $dateStr"
        git push origin main
    }
}

Register-ObjectEvent $watcher "Changed" -Action $action | Out-Null
Register-ObjectEvent $watcher "Created" -Action $action | Out-Null
Register-ObjectEvent $watcher "Deleted" -Action $action | Out-Null
Register-ObjectEvent $watcher "Renamed" -Action $action | Out-Null

Write-Host "Auto-sync watcher is running in background. Press Ctrl+C to stop." -ForegroundColor Green
while ($true) { Start-Sleep -Seconds 60 }
