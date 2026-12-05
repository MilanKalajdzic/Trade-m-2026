# Strategy: how we win Trade'M 2026

Numbers behind every claim here are in [RESEARCH.md](RESEARCH.md).

## The competition in one paragraph

Teams of 3 students get $1,000,000 of virtual USD and can buy or sell only BTC and ETH, at live
market prices. The **elimination round** runs Dec 7 00:00 to Dec 11 23:59 and the 20 teams with
the highest portfolio value go through. The **finals** run Dec 14 to Dec 18 and the top 3 win.
**The only score is the portfolio value in USD when the round closes.** No order book, no risk
penalty: we trade with the house at the live price. It is a timing and tournament game.

## Facts from the platform code (not in the rules)

- **Fee:** the app says 0.25% per trade. In live tests (Dec 5) normal fills cost only 0.04% to
  0.10% against the real market. Minimum trade $5; BTC trades in steps of 0.00001, ETH of 0.0001.
- **Price spikes:** the platform's price sometimes jumps about 1% above the real market for a few
  seconds, and it ignores our price limit. Two of our test buys filled 1.1% too high. The bot's
  price guard compares with Coinbase before every trade and waits until the price is normal.
  Spikes also hit the 10-minute valuations: a spike at a snapshot moves every long team's value.
- **Loans let us short:** borrow BTC or ETH (up to about 100% of the portfolio), sell it, buy it
  back later. The app shows a 2% fee, but none was charged in our live test; 10% interest at every
  00:00 (Polish time) is still to be measured. One loan at a time.
- **Leaderboard history:** every portfolio is valued every 10 minutes and everyone can see it.
  `python bot.py field` turns it into every team's BTC/ETH position.

## The main strategy: chase, then lock in

`python bot.py watch --auto --live` runs it, checking every minute:
1. **Chase:** hold a full ETH position until our value reaches the target.
2. **Lock in:** then go to cash and stay there for the rest of the round.

| | Elimination (top 20) | Finals (top 3, aim for 1st) |
|---|---|---|
| Direction | **short** ETH (default) | **short** ETH (default) |
| Target | **+0.25%** (just above the $1M idle wall) | **+4%** (`--round final` sets it) |
| Backtest | top 20 in 63.6% of rounds (worst field 55.1%) | 1st in 34.2% (worst 15.8%), top 3 in 45% |

**Why short:** most teams are long, so a short is the contrarian extreme: when the market drops we
reach the target while the crowd loses. With the measured costs (0.2% per trade, 0.2% per loan, about
0.6% per night for the midnight roll) short beat long in every simulated field (RESEARCH.md
sections 7 to 9). `--direction long` (or `TRADEM_DIRECTION=long`) switches back.

**The midnight roll** was tested live: the short is closed about 20 minutes before 00:00 and reopened
10 minutes after, so the 10% interest never applies. After a round ends the bot closes any short and
opens nothing (the leaderboard does not subtract loans, so none may be open at the final valuation).

**Watch the field:** if many teams sit far above the target late in a round, the cutoff is higher
than we planned for (`leaderboard`, `field`, `advise`).

## The downtrend playbook (market on Dec 4: BTC -40% in 30 days, ETH -37%)

1. **Do not short just because it is falling.** In four years of data, downtrends did not
   reliably continue: they bounced in 2023-24 and kept falling in 2025-26. Shorting costs at
   least 2.5% a day. The bot's view is a small tilt (about -0.3% a day for BTC), not a bet.
2. **Expect the field to buy the dip on day 1.** "Crypto is 40% off" is the obvious student
   trade. If the fall continues, every dip buyer drops below $1M and cash teams rise to the top.
   If it bounces, the dip buyers lead. Either way, most of the field will be long.
3. **Start in cash and let the field show itself.** In the backtest, cash was the best simple
   policy (51.6% top-20) because the average team bleeds fees. The optimizer only moves when
   the edge is at least 5 points of probability.
4. **Know our place in the $1M tie.** At the start every team, us included, sits at exactly
   $1,000,000, and the platform orders ties by something like registration time, not by name or
   id. `python bot.py leaderboard` shows where we sit among them; the optimizer reads it too. If
   20 or more tied teams sort ahead of us, never trading cannot get us into the top 20.
5. **Mind the $1M wall.** Idle teams sit at exactly $1,000,000. Every trade we make costs fees,
   so after trading we start just below that wall. Trade when it changes our odds, not for fun.
6. **High volatility makes the endgame bigger.** At 4% a day, teams spread apart fast, so being
   on the right side of the field in the last 24 hours matters more than ever.
7. **Shorts are a finals option, not a sure thing.** In two finals backtests, allowing shorts
   beat cash in downtrend rounds (43.1% vs 37.9%, then 35.6% vs 32.2%), but those subsets are
   small (+-6 points). The optimizer only picks a short when the numbers clearly favor it, and
   the bot closes it before midnight.

## Rule 1: fees kill high-frequency trading

Signals over 1 hour to 1 day predicted nothing in four years of data. Ten round trips cost 5%,
close to a whole 5-day move. Trend followers that trade 4 times a round finished last in the
backtest (6% top-3 in the finals). **We trade a few times a round at most.**

## Rule 2: it is a tournament, not an investment

We are ranked, so the question is always "which position gives the best chance of the top K",
never "which makes the most money". Everyone holds the same two coins, so the field moves
together and the middle never wins. `python bot.py advise` answers that question with 20,000
simulated paths, including fees, the field's positions and how often each team trades.

## Rule 3: read the leaderboard like a quant

`python bot.py field` estimates every team's total crypto exposure (reliable), its BTC/ETH
split (less reliable, the coins move together), how often it trades, and whether it is idle.
The "last 1h" column catches teams that just traded.

## Rule 4: the last 24 hours decide it

- **Ahead:** copy the exposure of the teams just behind us, so a market move cannot let them
  pass. The optimizer's menu includes "Copy #K" (the team at the cutoff).
- **Behind:** take the opposite exposure to the teams we must pass. If they are long, cash (or
  a short) is our chance.

## Rule 5: macro events

Both in the elimination round (Polish time):
- **Wed Dec 9, 20:00:** FOMC decision. Historically adds about a 1.7% extra move.
- **Thu Dec 10, 14:30:** US CPI.

The optimizer adds this volatility automatically when an event falls before the end.

## Rule 6: shorts only within a day

- Break-even is a fall of about 2.5% (2% loan fee + two 0.25% trades).
- **Never hold a loan over 00:00.** `watch` closes it 20 minutes before midnight. A short we
  still want is reopened after midnight ("rolling", 2.5% instead of 10%).
- Test the loan flow with $20 first: `python bot.py short --coin ETH --usd 20 --live`,
  then `python bot.py cover --live`.

## Who does what

| Role | Owns |
|---|---|
| **Infra** | The server, `watch` running 24/7, Discord alerts, the kill switch. |
| **Signals** | `signal` every morning, the event calendar, manual views if we have a strong one. |
| **Tournament desk** | `field` and `advise` every few hours, endgame calls, approving shorts. |

## Day-by-day plan

| When | What |
|---|---|
| Before Dec 6 | Register (deadline Dec 6). Run `demo`, `signal`, `backtest`. Set up the server and the Discord webhook. |
| Dec 7, first hours | `discover`, a $10 test trade, a $20 test short. Stay in cash while the field shows itself. Start `watch`. |
| Dec 7 to 10 | `watch --auto --live`. Check `field` twice a day. Extra attention around FOMC (Dec 9) and CPI (Dec 10). |
| Dec 11 (last day) | Endgame: `advise` every hour. Cover if we are inside the top 20, attack if not. |
| Dec 14 to 18 | Finals: `--round final --allow-short`. Pick a side early, cover late if leading. |

## Questions for the organizers' Discord

1. Is the 0.25% fee final?
2. Which time zone do the round times and the 00:00 loan interest use?
3. Do open loans count against the final value? Must they be repaid before the round ends?
4. **How are ties ranked?** Idle teams will sit at exactly $1,000,000.
5. Is the final ranking taken at 23:59:59 or from the last 10-minute snapshot?
6. Does everyone restart at $1M in the finals?
7. Is the 2023 API in the GitHub repo still supported, and what are the rate limits?
8. Can we convert BTC to ETH directly (one fee instead of two)?
9. Is the platform's price feed known to jump about 1% above the market at times (we saw it 11-15%
   of the time)? Which price is used for the final valuation? Are trades at spiked prices valid?
10. Is the 2% loan fee charged in the competition? We saw none in practice.
11. If the platform's price lags real exchanges, is trading on that lag allowed? Do not do it
   without a clear yes: the commission's decisions are final.
