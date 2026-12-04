# Monte Carlo Casino

Our toolkit for **Trade'M 2026**, the student crypto trading competition run by COMMON Polska,
the University of Warsaw and IBM Poland. Every team gets $1,000,000 of virtual USD, can trade
only BTC and ETH, and is ranked by portfolio value at the end of each 5-day round
(top 20 go to the finals, top 3 win).

The strategy is in [docs/STRATEGY.md](docs/STRATEGY.md). Read that first.

## What is in here

| File | What it does |
|---|---|
| `tradem/client.py` | API client. Uses the same routes as the platform's web app, logs in by itself, refreshes the token, and never sends a trade twice. |
| `tradem/exposure.py` | Estimates every team's BTC and ETH holdings from the leaderboard history (snapshots every 10 minutes). |
| `tradem/tournament.py` | Monte Carlo optimizer. Simulates thousands of price paths to the end of the round and picks the position with the best chance of finishing in the top K. |
| `tradem/executor.py` | Turns target weights into trades. Dry run by default, slippage limit on every trade, kill switch, daily trade budget. |
| `tradem/market.py` | Public BTC/ETH prices from Coinbase, volatility and correlation. |
| `tradem/demo.py` | A fake leaderboard on real prices, to try everything without logging in. |
| `bot.py` | The command line tool. |

## Setup

Python 3.10 or newer.

```bash
git clone https://github.com/MilanKalajdzic/monte-carlo-casino
cd monte-carlo-casino
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # then put your trade'm login in .env
python -m pytest        # should say all tests passed
```

Never commit `.env`. It holds your password. `.gitignore` already excludes it.

## Before trading opens (Dec 7)

1. **Try it without logging in:** `python bot.py demo`. It builds a fake leaderboard of 30 teams on
   the last 6 hours of real prices, shows the estimated holdings next to the true ones, then gives
   advice for our (fake) position.
2. **Check the API with your login:** `python bot.py discover`. It signs in, prints the raw answers
   from the platform, and saves them to `logs/discover.json`. If it ends with "Parsed OK", the bot
   can read our account. If you get 401 errors, set `TRADEM_AUTH_MODE=bearer` in `.env` and retry.
3. **Test one tiny trade** as soon as trading opens, to check the real fee and that orders work:
   `python bot.py rebalance --btc 0.00001 --band 0 --live` buys about $10 of BTC, and
   `python bot.py rebalance --btc 0 --band 0 --live` sells it again. Compare what the platform
   charged with the 0.25% fee we assume.

## During a round

| Command | What it shows or does |
|---|---|
| `python bot.py status` | Our holdings, value, weights, rank and the team at the cutoff. |
| `python bot.py field` | Estimated BTC/ETH exposure of every team. "last 1h" catches teams that just traded. |
| `python bot.py advise` | Every candidate position with its chance of finishing in the top K. |
| `python bot.py rebalance --btc 0 --eth 1` | Plan the trades to reach those weights. Add `--live` to send them. |
| `python bot.py watch` | Runs `advise` every 10 minutes and logs it. |
| `python bot.py watch --auto --live` | Also trades when the best position beats holding by at least 5 points of probability. |

Useful options for `advise` and `watch`:

- `--round final` switches to the finals (target top 3). Default is `elimination` (top 20).
- `--allow-short` adds short positions (they need a loan: 2% fee, 10% interest per night).
- `--view-eth 0.02` tells the model you expect ETH to rise 2% by the end. Default is no view.
- `--hours-left 5` overrides the time left in the round.

`watch --auto` only takes long positions. When the best position is a short, it prints a
message and you do it by hand.

## Safety

- **Dry run by default.** Nothing is sent without `--live`.
- **Kill switch:** create a file named `STOP` in the repo folder (`touch STOP`) and every trade is
  refused until you delete it.
- **Daily budget:** at most 12 live trades per day unless you pass `--max-trades`.
- **Slippage limit:** every order has a worst acceptable rate (default 0.5% away), so a sudden
  move cancels it instead of filling at a bad price.
- **Logs:** `logs/trades.csv`, `logs/advice.csv`, `logs/field_*.csv`. They contain wallet ids, so
  they are git-ignored too.

## Running it 24/7

The round runs 120 hours straight. Run `watch` on a small cloud server, not a laptop that goes to
sleep. With tmux: `tmux new -s casino`, run `python bot.py watch`, then press Ctrl+B then D to
leave it running. Use `tmux attach -t casino` to come back.

## Assumptions to confirm on Discord

These come from reading the platform's web app code, not from an official spec:

1. The fee is 0.25% per trade.
2. Round times and the 00:00 loan interest are Polish time (CET). Set `ROUND_END` in `.env` if not.
3. Loans: 2% fee up front, 10% interest charged every day at 00:00, one loan at a time.
4. Open loans count against the final value. Ask whether they must be repaid before the end.
5. The leaderboard `id` is the account id. If `status` cannot find us, set `TRADEM_TEAM_NAME`.
6. Everyone restarts at $1,000,000 in the finals.

## Tests

`python -m pytest` runs 51 tests offline (fake HTTP sessions and simulated markets). They cover
the login flow, retries, trade planning, the kill switch, exposure estimation and the optimizer.
