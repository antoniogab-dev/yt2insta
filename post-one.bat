@echo off
REM Reposts ONE Short you choose, right now. Good for the first test.
setlocal
set /p LINK="Paste the YouTube Short link and press Enter: "
call "%~dp0start.bat" post "%LINK%"
endlocal
