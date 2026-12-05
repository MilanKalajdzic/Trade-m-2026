#!/usr/bin/env bash
# Keeps the bot running on a Linux server: restarts it 30 seconds after it stops.
# Run from the repo folder, ideally inside tmux:  ./scripts/run_forever.sh
# Other arguments:                                ./scripts/run_forever.sh watch
ARGS="${*:-watch --auto --live}"
while true; do
    echo "$(date -Is) starting: python3 bot.py $ARGS"
    python3 bot.py $ARGS
    echo "$(date -Is) bot stopped (exit code $?). Restarting in 30 seconds."
    sleep 30
done
