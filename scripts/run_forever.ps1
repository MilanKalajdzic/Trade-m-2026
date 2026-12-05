# Keeps the bot running on Windows: restarts it 30 seconds after it stops (crash, network drop).
# Run from the repo folder:
#   powershell -ExecutionPolicy Bypass -File scripts\run_forever.ps1
# Other arguments:
#   powershell -ExecutionPolicy Bypass -File scripts\run_forever.ps1 -BotArgs "watch"
# To quit: press Ctrl+C, then Ctrl+C again while it waits to restart.
param([string]$BotArgs = "watch --auto --live")
while ($true) {
    Write-Host "$(Get-Date -Format s) starting: python bot.py $BotArgs"
    & python bot.py @($BotArgs -split ' ')
    Write-Host "$(Get-Date -Format s) bot stopped (exit code $LASTEXITCODE). Restarting in 30 seconds."
    Start-Sleep -Seconds 30
}
