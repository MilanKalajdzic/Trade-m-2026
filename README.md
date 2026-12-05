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
| `tradem/lockin.py` | **The lock-in strategy** that `watch` runs by default (see STRATEGY.md). |
| `tradem/tournament.py` | **Monte Carlo rank optimizer.** Simulates 20,000 paths to the end of the round and picks the position with the best chance of finishing in the top K, after fees, loan costs and event volatility. |
| `tradem/exposure.py` | Estimates every team's BTC/ETH position, how often it trades, and whether it is idle, from the leaderboard history. |
| `tradem/signals.py` | Trend view calibrated on 4 years of hourly data (small on purpose, see RESEARCH.md). |
| `tradem/events.py` | FOMC / CPI calendar with measured extra volatility. |
| `tradem/shorts.py` | Short selling through loans: open, cover, and the midnight guard. |
| `tradem/autopilot.py` | The decision rules `watch` follows (tested on their own). |
| `tradem/backtest.py` | Replays 285 historical rounds against a simulated field of 59 teams. |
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
| `python bot.py watch` | Runs the **chase-and-lock strategy** every minute: hold ETH (long, or short with `--direction short`) until the target (+0.25% elimination, +5% with `--round final`, or `--target 0.03`), then cash. Records the full leaderboard, sends Discord alerts. `--strategy optimizer` follows the Monte Carlo optimizer instead. |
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
- **Midnight guard:** with `--auto` (or `--auto-cover`), `watch` closes any short 20 minutes
  before 00:00 Polish time, waking up early to do it. Without it, it sends a Discord warning.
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

- Windows: `powershell -ExecutionPolicy Bypass -File scripts\run_forever.ps1`
- Linux server (inside tmux): `./scripts/run_forever.sh`

Both run `watch --auto --live` unless you pass other arguments.

**Windows must not sleep:** Settings, System, Power, set "When plugged in, put my device to sleep
after" to Never, keep the laptop plugged in, and set closing the lid to "Do nothing" (or keep it
open). A small cloud server is safer than a laptop: the same `run_forever.sh` works there.

Only run the bot on **one** machine at a time, or two copies will trade against each other.

## Assumptions to confirm on Discord

From the platform's web app code, not an official spec: the 0.25% fee, loan terms (2% fee, 10%
interest at 00:00 Polish time), that open loans count against the final value, and that the
leaderboard id is the account id. The full question list is at the end of STRATEGY.md. The loan
API is untested with a real account: test a $20 short before trusting it.

## Tests

`python -m pytest` runs 89 tests offline: login and retries, trade planning, shorts and the
midnight guard, exposure estimation, the optimizer, signals, events, alerts and the backtest.
