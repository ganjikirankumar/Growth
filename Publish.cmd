@echo off
setlocal
cd /d "%~dp0"
where git >nul 2>nul || goto missing
where gh >nul 2>nul || goto missing
gh auth status || gh auth login -h github.com -p https -w
if errorlevel 1 goto fail
if not exist .git git init -b main
if errorlevel 1 goto fail
git remote get-url origin >nul 2>nul
if not errorlevel 1 (
    echo An origin already exists. No changes were pushed.
    goto done
)
git add .gitignore .env.example .gitattributes *.cmd *.py README.md requirements.txt render.yaml alembic.ini migrations routes services static templates tests
if errorlevel 1 goto fail
git diff --cached --quiet || git commit -m "Build Growth sandbox storefront and member services"
if errorlevel 1 goto fail
gh repo create Growth --private --source=. --remote=origin --push
if errorlevel 1 goto fail
echo Growth has been pushed to a private repository.
goto done
:missing
echo Install Git for Windows and GitHub CLI, then reopen this launcher.
goto done
:fail
echo Publishing failed. Check your Git identity, network, GitHub login and repository name.
:done
pause
