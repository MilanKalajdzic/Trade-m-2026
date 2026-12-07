# Monte Carlo Casino

Our bot for **Trade'M 2026**, the student crypto trading competition run by COMMON Polska, the
University of Warsaw and IBM Poland. Every team gets $1,000,000 of virtual USD, can trade only
BTC and ETH, and is ranked by portfolio value at the end of each 5-day round (top 20 go to the
finals, top 3 win).

- **[docs/STRATEGY.md](docs/STRATEGY.md):** how we win, including the downtrend playbook. Read first.
- **[docs/RESEARCH.md](docs/RESEARCH.md):** the evidence: 4 years of data, signal tests, tournament backtest.

## What it does

| Part | What it does |
|---|---|
| `tradem/bellman.py` | **The Bellman controller** that `watch` runs by default: dynamic programming over (hour, our value, ETH move, position) for the best chance of the top K, re-planned every hour from the live field (see STRATEGY.md). |
| `tradem/volatility.py` | Hour-by-hour volatility forecast (HAR model, time-of-day profile, fat tails) that the controller plans with. |
| `tradem/chase.py`, `tradem/lockin.py` | The simpler chase-and-lock strategy (`watch --strategy lockin`). |
| `tradem/tournament.py` | **Monte Carlo rank optimizer.** Simulates 20,000 paths to the end of the round and picks the position with the best chance of finishing in the top K, after fees, loan costs and event volatility. |
| `tradem/exposure.py` | Estimates every team's BTC/ETH position, how often it trades, and whether it is idle, from the leaderboard history. |
| `tradem/signals.py` | Trend view calibrated on 4 years of hourly data (small on purpose, see RESEARCH.md). |
| `tradem/events.py` | FOMC / CPI calendar with measured extra volatility. |
| `tradem/shorts.py` | Short selling through loans: open, cover, and the midnight guard. |
| `tradem/autopilot.py` | The decision rules `watch` follows (tested on their own). |
| `tradem/backtest.py` | Replays 285 historical rounds against a simulated field (`backtest` for the optimizer, `league` for the controller vs chase-and-lock). |
| `tradem/executor.py` | Turns target weights into trades: dry run by default, price guard, order splitting, kill switch, daily budget. |
| `tradem/execution.py` | Price guard: waits out the platform's price spikes before each trade, reads real fill prices. |
| `tradem/client.py` | API client for the live platform (same routes as its web app). |
| `tradem/alerts.py` | Discord alerts. |
| `bot.py` | The command line tool. |

## Setup

Python 3.10 or newer.

**Windows (PowerShell):** run each line on its own (PowerShell 5 does not understand `&&`).

```
git clone https://github.com/MilanKalajdzic/Monte-Carlo-Casino
cd Monte-Carlo-Casino
pip install -r requirements.txt
copy .env.example .env
python -m pytest
```

**Mac / Linux:**

```bash
git clone https://github.com/MilanKalajdzic/Monte-Carlo-Casino
cd Monte-Carlo-Casino
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m pytest
```

Then put your trade'm login in `.env`. Never commit `.env`: it holds your password.
If `python` opens the Microsoft Store on Windows, use `py` instead.

## Commands

No login needed (try these now):

| Command | What it does |
|---|---|
| `python bot.py signal` | Trend, volatility, expected moves, upcoming events, time to the next loan interest charge. |
| `python bot.py demo` | Fake leaderboard of 30 teams on real prices: estimated vs true positions, then advice. |
| `python bot.py backtest` | Replays 4 years of 5-day rounds against a simulated field. Add `--round final` for top 3 of 20. |
| `python bot.py league` | The Bellman controller vs chase-and-lock vs cash on the same 285 rounds. `--field idle/default/competitive/shorting`, `--round final`. Takes several minutes. |

With your login:

| Command | What it does |
|---|---|
| `python bot.py selftest` | Checks login, wallets, prices, leaderboard, loans and the leaderboard recorder. `--live` adds two $1,000 BTC round trips that measure the real cost per trade; `--live --short` also tests a $20 short. Run this first. |
| `python bot.py discover` | Signs in and saves the raw API answers to `logs/discover.json`. |
| `python bot.py status` | Holdings, value, exposure, open short, rank, the team at the cutoff. |
| `python bot.py field` | Every team's estimated position, trade count, and whether it is idle. |
| `python bot.py advise` | Every candidate position with its chance of the top K. |
| `python bot.py rebalance --btc 0 --eth 1` | Plans trades to reach those weights. Add `--live` to send. |
| `python bot.py short --coin ETH --weight 0.5` | Borrows and sells ETH worth 50% of the portfolio. Add `--live`. |
| `python bot.py cover` | Buys back and repays the open short. Add `--live`. |
| `python bot.py watch` | Runs the **Bellman controller**: every hour it re-plans from the live leaderboard (prints the chance of the top K for each position: short, half short, cash, half long, long), every minute it acts on the plan. Closes shorts before midnight, moves on from the elimination to the finals by itself. Records the full leaderboard, sends Discord alerts. It plays for the top 20 in the elimination (to qualify) and for 1st place in the finals; it re-plans every 15 minutes (`--replan`). `--loan-correction off` reads other teams' leaderboard values as shown instead of subtracting their open loans. With Discord set up it posts a status (value, position, chance, rank, time left) every 4 hours (`--status-every`, 0 for none). `--strategy lockin` runs the simpler chase-and-lock (`--direction`, `--target`), `--strategy optimizer` the Monte Carlo optimizer. |
| `python bot.py record` | Only records the full leaderboard (use it when `watch` is not running). |
| `python bot.py pricecheck` | Compares the platform's BTC/ETH prices with Coinbase for 10 minutes and reports how often and how long it spikes. No trades. |
| `python bot.py watch --auto --live` | Also trades. |

Options for `advise`, `watch` and `demo`:

- `--round final` targets the top 3 instead of the top 20.
- `--allow-short` adds shorts (50% and 100%, BTC or ETH) to the menu.
- `--view-btc -0.03` overrides the trend view with your own expected move. `--no-signal` turns it off.
- `--no-events` ignores FOMC / CPI. `--hours-left 5` overrides the time left.

## Keep the recorder running

The platform's own leaderboard history only contains the top 5 teams. The bot saves the full
leaderboard (all teams) after every 10-minute valuation, to `logs/ranking_history.jsonl`, while
`watch` or `record` runs. The position estimator can only see teams for the time it was recorded,
so start `watch` (or `record`) before the round begins and keep it running on one machine.

## Safety

- **Dry run by default.** Nothing is sent without `--live`, and `--live` asks you to type YES
  (skip with `--yes`, which `watch` does not need).
- **Kill switch:** a file named `STOP` in the repo folder blocks every trade. Windows:
  `New-Item STOP` (remove with `Remove-Item STOP`). Mac/Linux: `touch STOP`.
- **Midnight guard:** with `--auto`, `watch` closes any short 20 minutes before 00:00 Polish time
  (8 minutes on a round's last night: after the 23:50 valuation) and reopens it
  after midnight if the plan still wants it. Without `--auto`, it sends a Discord warning.
- **Loans on the leaderboard:** the live leaderboard does not subtract open loans; the organizers
  confirmed the final ranking does. The bot subtracts other teams' loans when it reads the field,
  keeps a short through the last 23:50 valuation, closes it at 23:52 (before the midnight interest),
  and stays quiet around round starts and ends.
- **Daily budget:** at most 12 live trades a day unless you pass `--max-trades`.
- **Price guard:** the platform ignores the price limit we send, and its price sometimes jumps
  about 1% above the real market for a few seconds. Before every trade (and every $100k chunk of
  a big one) the bot compares the platform's price with Coinbase and waits, up to 3 minutes, until
  it is within 0.3%. After each fill it compares the fill with Coinbase and warns about bad fills.
  Options: `--max-dev 0.003`, `--chunk 100000`, `--no-guard`.
- **Logs:** `logs/trades.csv`, `logs/advice.csv`, `logs/field_*.csv`. They contain wallet ids
  and are git-ignored.

## Discord alerts

In your Discord server: Server Settings, Integrations, Webhooks, New Webhook, copy the URL, and
put it in `.env` as `DISCORD_WEBHOOK_URL=...`. `watch` then posts when the best position
changes, when we cross the cutoff, every trade, short warnings near midnight, and errors.

## Running it 24/7

Each round runs 120 hours straight, so the bot must not stop.

**Auto-restart:** these scripts restart the bot 30 seconds after it stops (crash, network drop):

- Windows: `scripts\run_forever.bat` (or `powershell -ExecutionPolicy Bypass -File scripts\run_forever.ps1`)
- Linux server (inside tmux): `./scripts/run_forever.sh`

All three run `watch --auto --live` (the Bellman controller) unless you pass other arguments, which
go to `bot.py` unchanged: `scripts\run_forever.bat watch --auto --live --sticky 0`. Check the
"starting:" line, and that the bot does not print "ADVICE ONLY". Leave it
running: it plays practice until the elimination starts, goes quiet for the half hour before each
round starts and the hour after each round ends, and moves on to the finals by itself.

**Windows must not sleep:** Settings, System, Power, set "When plugged in, put my device to sleep
after" to Never, keep the laptop plugged in, and set closing the lid to "Do nothing" (or keep it
open). A small cloud server is safer than a laptop: the same `run_forever.sh` works there.

**Do not click inside the bot's PowerShell window.** Clicking (or selecting text to copy) puts it
in "Select" mode (the title bar says so), which **pauses the bot** until you press Esc. A pause
over 23:40 would leave a short open at midnight. Turn it off: right-click the title bar,
Properties (and Defaults), untick "QuickEdit Mode". The bot prints a warning when it was paused.

Only run the bot on **one** machine at a time, or two copies will trade against each other.

## Assumptions to confirm on Discord

From the platform's web app code, not an official spec: the 0.25% fee, loan terms (2% fee, 10%
interest at 00:00 Polish time), that open loans count against the final value, and that the
leaderboard id is the account id. The full question list is at the end of STRATEGY.md. The loan
API is untested with a real account: test a $20 short before trusting it.

## Tests

`python -m pytest` runs 89 tests offline: login and retries, trade planning, shorts and the
midnight guard, exposure estimation, the optimizer, signals, events, alerts and the backtest.
