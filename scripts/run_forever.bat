@echo off
rem Keeps the bot running on Windows: restarts it 30 seconds after it stops (crash, network drop).
rem Run from the repo folder:
rem   scripts\run_forever.bat                                   runs: python bot.py watch --auto --live
rem   scripts\run_forever.bat watch --auto --live --sticky 0    every argument goes to bot.py unchanged
rem To quit: press Ctrl+C and answer Y.
set "ARGS=%*"
if "%ARGS%"=="" set "ARGS=watch --auto --live"
:loop
echo %date% %time% starting: python bot.py %ARGS%
python bot.py %ARGS%
echo %date% %time% bot stopped (exit code %errorlevel%). Restarting in 30 seconds.
timeout /t 30 /nobreak >nul
goto loop
