@echo off
setlocal
cd /d "%~dp0"
where uv >nul 2>&1
if errorlevel 1 (
  echo Please install uv first. See docs/OPERATIONS.md.
  pause
  exit /b 1
)
uv run --no-project --python 3.12 --with playwright==1.65.2 --with greenlet==3.5.6 python -I -B -c "from playwright.sync_api import sync_playwright; print('Ready. Open the dashboard and choose SIS.')"
if errorlevel 1 pause
