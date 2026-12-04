# Strategy: how we win Trade'M 2026

## The competition in one paragraph

Teams of 3 students get $1,000,000 of virtual USD and can buy or sell only BTC and ETH, at live
market prices. The **elimination round** runs Dec 7 00:00 to Dec 11 23:59 and the 20 teams with
the highest portfolio value go through. The **finals** run Dec 14 to Dec 18 and the top 3 win
diplomas and prizes (up to PLN 1,500 per person). **The only score is the portfolio value in USD
when the round closes.** No Sharpe ratio, no risk penalty, no code review.

There is no order book and nobody to trade against: we trade with the house at the live price.
So this is not a Rotman-style market making case. It is a timing and tournament game.

## Facts from the platform code (not in the rules)

- **Fee: 0.25% per trade**, so 0.5% to get in and back out. Minimum trade $5.
- No order book: the bid/ask in the app is cosmetic, so even $1M fills at the live price.
- **Loans exist**, which means we can short: borrow BTC or ETH, sell it, buy it back later.
  Cost: **2% fee up front + 10% interest per day, charged at 00:00**. One loan at a time.
- **Leaderboard history:** every portfolio is valued every 10 minutes and the history is
  available to all teams. Our `field` command turns it into everyone's BTC/ETH holdings.

## Rule 1: fees kill high-frequency trading

A typical 5-day move is about 6% for BTC and 8% for ETH (one standard deviation). Ten round
trips cost 5%, nearly the whole move. No minute-level BTC/ETH signal beats 0.5% per round trip.
**Trade a few times a day at most, and only when it changes our chances.**

## Rule 2: it is a tournament, not an investment

We are ranked, so the goal is never "make the most money". It is "be different from the other
teams, in the right direction, at the right time".

- Every team holds the same two coins, so the field moves together. **Teams in the middle
  almost never win.** The top 3 are usually teams at an extreme: the most long in a rally, the
  most in cash (or short) in a drop.
- **Elimination (top 20 of many):** moderately aggressive is enough. Many teams will sit in cash
  or barely trade.
- **Finals (top 3 of 20):** pick an extreme. For a long, ETH is usually the better tool because it
  moves more (check `advise`: it uses the latest volatility).

`python bot.py advise` does this math for us. It simulates thousands of price paths and, for each
candidate position, counts how often we finish in the top K, after fees.

## Rule 3: read the leaderboard like a quant

`python bot.py field` regresses each team's 10-minute value changes on BTC and ETH returns. That
gives their **total crypto exposure** (very reliable) and their **BTC/ETH split** (less reliable,
because the two coins move together). The "last 1h" column flags teams that just traded.

## Rule 4: the last 24 hours decide it

- **Ahead:** copy the exposure of the teams just behind us. If they hold ETH, we hold ETH, so a
  market move cannot let them pass us. (Sailors call this covering.)
- **Behind:** take the opposite exposure to the teams just above us, as large as possible. If
  they are long, go to cash, or short for the day if we need a big move.

The optimizer's menu includes "Copy #K" positions (the team at the cutoff), so `advise` will
suggest covering by itself when it is the best move.

## Rule 5: use the macro calendar

Both fall in the elimination round (Polish time):

- **Wed Dec 9, 20:00:** Fed rate decision (FOMC), press conference at 20:30.
- **Thu Dec 10, 14:30:** US inflation report (CPI).

Expect big moves. If we are safely in the top 20, cover the field (or sit in cash if the field is
in cash). If we need to catch up, these are our chances. Check the calendar for the finals week.

## Rule 6: loans only within a day, and only on purpose

- A short has to fall about 2.5% just to break even (2% fee + two 0.25% trades).
- **Never hold a loan past 00:00**, or it costs another 10%.
- Best use: a last-day catch-up when the leaders are long and the market looks weak.
- Test the loan flow with a tiny amount first. The bot does not open loans by itself.

## Who does what

| Role | Owns |
|---|---|
| **Infra** | The server, `watch` running 24/7, the API client, logs, the kill switch. |
| **Signals** | Market view (`--view-btc` / `--view-eth`), volatility, the event calendar. |
| **Tournament desk** | `field` and `advise` every few hours, endgame decisions, final call on trades. |

## Day-by-day plan

| When | What |
|---|---|
| Before Dec 6 | Register (deadline Dec 6). Run `demo`. Set up the server. |
| Dec 7, first hour | `discover`, then one $10 test trade to confirm fees. Pick a starting position with `advise`. |
| Dec 7 to 10 | `watch` running, at most a few trades a day. Re-check around FOMC and CPI. |
| Dec 11 (last day) | Endgame: check `field` and `advise` every hour. Cover if safe, attack if not. |
| Dec 14 to 18 | Finals: target top 3 (`--round final`). Take an extreme early, cover late if leading. |

## Questions for the organizers' Discord

1. Is the 0.25% fee final?
2. Which time zone do the round times and the 00:00 loan interest use?
3. Do open loans count against the final value? Must they be repaid before the round ends?
4. Does everyone restart at $1M in the finals?
5. Is the 2023 API in the GitHub repo still supported, and what are the rate limits?
6. Can we convert BTC to ETH directly (one fee instead of two)?
7. If the platform's price lags real exchanges, is trading on that lag allowed? Do not do it
   without a clear yes: the commission rules on anything not in the regulations, and its
   decisions are final.
