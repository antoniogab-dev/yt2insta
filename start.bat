@echo off
REM Starts yt2insta: watches your YouTube channel and reposts each new Short on Instagram.
REM The window always waits for a key at the end, so any error stays on screen.
setlocal
cd /d "%~dp0"
title yt2insta

where uv >nul 2>nul
if errorlevel 1 (
  echo [yt2insta] "uv" was not found.
  echo Install it with:  winget install astral-sh.uv
  echo Then sign out of Windows and back in ^(or restart^), and open start.bat again.
  goto :end
)
if not exist .env (
  copy config.example.env .env >nul
  echo [yt2insta] Created the .env file. Open it in Notepad, fill it in and run start.bat again.
  start "" notepad .env
  goto :end
)

cd app
uv run python -m yt2insta %*
if errorlevel 1 (
  echo.
  echo [yt2insta] Something went wrong. Copy the messages above and send them.
)

:end
echo.
pause
endlocal
