# Keeps the bot running on Windows: restarts it 30 seconds after it stops (crash, network drop).
# Run from the repo folder:
#   powershell -ExecutionPolicy Bypass -File scripts\run_forever.ps1
#       runs: python bot.py watch --auto --live
#   powershell -ExecutionPolicy Bypass -File scripts\run_forever.ps1 watch --auto --live --sticky 0
#       every argument after the script name goes to bot.py unchanged
# Check the "starting:" line: it shows exactly what runs. scripts\run_forever.bat does the same.
# To quit: press Ctrl+C, then Ctrl+C again while it waits to restart.
$botArgs = @($args)
if ($botArgs.Count -ge 2 -and $botArgs[0] -eq '-BotArgs') {      # older form: -BotArgs "watch --auto"
    $botArgs = @($botArgs[1] -split ' ' | Where-Object { $_ }) + @($botArgs | Select-Object -Skip 2)
}
if ($botArgs.Count -eq 0) { $botArgs = @('watch', '--auto', '--live') }
while ($true) {
    Write-Host "$(Get-Date -Format s) starting: python bot.py $($botArgs -join ' ')"
    & python bot.py @botArgs
    Write-Host "$(Get-Date -Format s) bot stopped (exit code $LASTEXITCODE). Restarting in 30 seconds."
    Start-Sleep -Seconds 30
}
