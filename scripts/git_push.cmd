@echo off
setlocal
cd /d "%~dp0\.."

echo === Checking Git status in %CD% ===
git status -sb
if errorlevel 1 (
    echo [ERROR] Git repository not initialized here. Run: git init ^&^& git branch -M main
    exit /b 1
)

set "COMMIT_MSG=%~1"
if "%COMMIT_MSG%"=="" set "COMMIT_MSG=Update JARVIS Desktop"

git add -A
echo === Staged changes (verify no data/, logs/, or .env appear) ===
git status -sb

git diff --cached --quiet
if %errorlevel%==0 (
    echo No new changes to commit. Pushing existing commits...
) else (
    git commit -m "%COMMIT_MSG%"
    if errorlevel 1 exit /b 1
)

git push
endlocal
