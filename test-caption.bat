@echo off
REM Test: reposts ONE Short with a short, simple caption, to check that captions reach Instagram.
setlocal
set /p LINK="Paste the YouTube Short link and press Enter: "
call "%~dp0start.bat" post "%LINK%" --caption "Teste de legenda do yt2insta"
endlocal
