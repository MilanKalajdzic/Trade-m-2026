# Strategy: how we win Trade'M 2026

> This is the plan as we played it in December 2026. Its backtest numbers come from simulated rivals that
> turned out too weak: see [against realistic rivals](../README.md#against-realistic-rivals).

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
  back later. The app shows a 2% fee; we measured 0.2%, taken from USD when the loan opens. 10%
  interest at every 00:00 (Polish time), which we never pay: shorts are rolled. One loan at a time.
- **The live leaderboard does not subtract open loans**, but the organizers confirmed (Dec 7) that
  the final ranking does. Teams with an open short show the cash from the sale as value; the bot
  detects those jumps and subtracts the debt when it reads the field.
- **Leaderboard history:** every portfolio is valued every 10 minutes and everyone can see it.
  `python bot.py field` turns it into every team's BTC/ETH position.

## The main strategy: the Bellman controller

`python bot.py watch --auto --live` runs it (the auto-restart scripts do too). It answers one
question, every minute: **which position gives the best chance of finishing in the top K?**

It solves the round as a control problem by backward induction (a Bellman equation) over:
- **state:** the hour, our value, how far ETH has moved, and the position we hold;
- **positions:** short ETH (97%, with a loan), half short, cash, half long, long ETH;
- **costs:** fees on every change, the loan fee on a new short, the nightly roll of a short
  (closed before 00:00, reopened after), buying back a short at the end of the round;
- **market:** hour-by-hour volatility from our forecast (HAR model, time-of-day profile, FOMC
  and CPI), fat tails, no view on direction (nothing predicts it, RESEARCH.md section 10);
- **the field:** every team's estimated position and how often it trades, from the leaderboard
  history, simulated to the end of the round. That gives where the cutoff (the K-th best team)
  lands for every possible ETH move. This is the part no simple rule has.

Every hour it re-plans and prints the chance of the top K for each position. It needs no state
file: a restart picks up from the account as it is. What it does by itself:
- **Behind an idle field** ($1M wall): get above the wall with the cheapest position, then cash
  (the lock-in, but with the level set by the time left and the costs).
- **Behind a long field:** go against the crowd (cash or short), and once ahead, copy the
  cutoff team's exposure so the market cannot take the lead away.
- **Ahead:** shrink risk to what protects the lead; **far behind late:** take the bold position.

**Backtest (285 historical 5-day rounds, every short pays its nightly roll, ties against us):**

| Elimination, chance of top 20 of 60 | Idle | Default | Competitive | Shorting | Worst | Average |
|---|---|---|---|---|---|---|
| Cash | 0.0% | 33.0% | 42.1% | 35.1% | 0.0% | 27.6% |
| Short chase +0.25% (old default) | 77.5% | 50.9% | 50.2% | 54.7% | 50.2% | 58.3% |
| Long chase +0.25% | 89.5% | 45.3% | 44.9% | 51.2% | 44.9% | 57.7% |
| **Bellman** | **91.6%** | **62.5%** | **64.2%** | **64.6%** | **62.5%** | **70.7%** |

| Finals, top 3 of 20 (chance of top 3 / of 1st) | Idle | Default | Competitive | Shorting | Average |
|---|---|---|---|---|---|
| Short chase +4% (old default) | 29.5% / 25.6% | 27.7% / 23.9% | 28.1% / 23.9% | 20.0% / 11.9% | 26.3% / 21.3% |
| Long chase +4% | 37.9% / 19.3% | 23.9% / 13.7% | 23.9% / 13.3% | 21.8% / 11.6% | 26.9% / 14.5% |
| Short chase +0.25% | 49.1% / 27.7% | 37.9% / 22.5% | 37.5% / 21.8% | 25.3% / 5.3% | 37.5% / 19.3% |
| **Bellman, goal top 3** | **57.9%** / 28.8% | **48.4%** / 27.7% | **45.6%** / 24.2% | **42.8%** / 19.3% | **48.7%** / 25.0% |
| **Bellman, goal 1st** | 45.3% / **35.8%** | 39.3% / **32.6%** | 36.5% / **31.6%** | 35.8% / **26.3%** | 39.2% / **31.6%** |

**Goals:** only 1st place counts for us. In the elimination it plays for the top 20, because
qualifying is all that round decides (the finals restart at $1M), and playing for 1st there would
only raise the risk of not qualifying. In the finals it plays for 1st place (31.6% on average in
the backtest, against 21.3% for the old default). `--goal-rank` overrides the goal of the round
it starts in.

**Fallback:** `--strategy lockin` runs the old chase-and-lock (short ETH until +0.25% in the
elimination, +4% in the finals, then cash).

**Watch the field:** the controller is only as good as its picture of the other teams. Keep
`watch` (or `record`) running from before the round starts so the leaderboard history is complete.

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

- Opening a short costs about 0.3% (0.2% loan fee + one trade); each night it is kept costs about
  0.6% more (closed before 00:00, reopened after: two trades and a new loan fee).
- **Never hold a loan over 00:00.** `watch` closes it 20 minutes before midnight (15 on a round's
  last night). A short the plan still wants is reopened 10 minutes after midnight.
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
| Now to Dec 6 | `watch --auto --live` running 24/7 with the auto-restart script (it plays practice, so we see it work). |
| Dec 7 to 11 | Leave it running. Check its hourly plan lines and `field` twice a day. Extra attention around FOMC (Dec 9) and CPI (Dec 10). |
| Dec 11 (last day) | It keeps a short through the 23:50 valuation, closes it at 23:52, and stays quiet for an hour after the end. |
| Dec 14 to 18 | It moves on to the finals by itself (top 3; restart with `--goal-rank 1` to play for 1st only). |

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
10. Is the 2% loan fee charged in the competition? We measured 0.2% in practice.
11. If the platform's price lags real exchanges, is trading on that lag allowed? Do not do it
   without a clear yes: the commission's decisions are final.
12. The leaderboard does not subtract open loans. Will the final ranking use real value (debt
   subtracted)?
