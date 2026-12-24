# Research notes

Everything here is reproducible: `python bot.py signal` and `python bot.py backtest`
(add `--round final` for the finals format). Data: Coinbase hourly BTC-USD and ETH-USD,
Dec 2022 to Dec 2026 (35,041 hours).

## The market right now (Dec 4, 2026)

| | Price | 30 days | 7 days | Trend score | Volatility |
|---|---|---|---|---|---|
| BTC | $48,100 | -40% | -20% | -2.06 (strong downtrend) | 4.2% per day |
| ETH | $1,530 | -37% | -8% | -1.13 (downtrend) | 4.0% per day |

## 1. Do trends predict the next days?

Signal: return over a lookback, divided by volatility. Correlation with the forward return,
first 60% of the data | last 40% (out of sample), non-overlapping samples:

| Lookback | Next 24h (BTC) | Next 120h (BTC) | Next 24h (ETH) | Next 120h (ETH) |
|---|---|---|---|---|
| 1 hour | +0.006 / +0.014 | -0.139 / +0.057 | -0.017 / +0.006 | -0.143 / -0.031 |
| 1 day | +0.022 / +0.038 | +0.025 / -0.010 | -0.006 / +0.041 | -0.016 / -0.019 |
| 7 days | +0.034 / +0.080 | +0.016 / +0.053 | +0.018 / +0.052 | +0.032 / +0.036 |
| 30 days | +0.029 / +0.073 | +0.069 / +0.104 | +0.044 / +0.074 | +0.109 / +0.097 |

- **Short lookbacks (1 hour to 1 day) predict nothing.** With a 0.25% fee, fast trading loses.
- **Longer trends (3 to 30 days) predict the next 1 to 5 days**, weakly (correlation 0.03 to 0.10)
  but in both periods and both coins.

## 2. Up and down are not the same

Fitting up and down trends separately (pooled BTC + ETH, horizons 24 / 72 / 120h):

| Period | Uptrend slope | Downtrend slope |
|---|---|---|
| First half | +0.230 (se 0.045) | **-0.150** (se 0.080): downtrends bounced |
| Second half | +0.038 (se 0.057) | **+0.170** (se 0.054): downtrends continued |
| All | **+0.158** (se 0.035) | +0.068 (se 0.045), not significant |

Uptrends continue. Downtrends are a coin flip that changed sign between periods. In the
weakest 10% of trend readings, BTC still went up over the next day 56% of the time: crashes
pull the average down through fat tails, not through steady drift.

**What the bot does with it:** half of each slope, capped at 0.3 standard deviations. Today
that means an expected BTC move of about -0.3% per day: a tilt, not a bet.

The ETH-vs-BTC spread has no reliable trend either (signs flip between periods), so the bot
never bets on one coin beating the other.

## 3. FOMC moves crypto

Over 31 FOMC decisions (2023 to 2026), the 6 hours around the decision had an extra move of
**1.66% (BTC) and 1.78% (ETH)** standard deviation on top of normal volatility. The optimizer
adds this when an event falls before the end of the round. CPI is set to about 60% of that
(an estimate, not measured).

## 4. Tournament backtest

Each 5-day window of history is a round. A simulated field trades it: 20% cash (idle),
30% buy and hold (BTC, ETH or 50/50), 20% random daily traders, 15% trend followers,
10% dip buyers, 5% gamblers. Then each of our policies plays the same round against the same
field. 285 rounds, 58 starting in a downtrend and 89 in an uptrend. Each figure is +-3 points.

| Policy | Elimination: top 20 of 60 | in downtrends | Finals: top 3 of 20 | in downtrends |
|---|---|---|---|---|
| Cash all round | 51.6% | 51.7% | 37.2% | 37.9% |
| All-in ETH, hold | 38.6% | 37.9% | 25.3% | 29.3% |
| Trend follower | 23.2% | 22.4% | 6.0% | 6.9% |
| **Optimizer** | 51.9% | 50.0% | **40.4%** | 41.4% |
| **Optimizer + shorts** | **53.7%** | **53.4%** | **40.4%** | **43.1%** |

What we learned building it:

- **Fees and bad timing make the average team lose.** Trend followers (4.4 trades a round)
  finish last. Cash is a strong default because the field bleeds.
- **Idle teams form a wall at exactly $1,000,000.** The first optimizer ignored that teams
  which never trade stay at exactly $1M, and thought half of them would pass us. It gave up
  winning ties and lost to plain cash. The fix: every team gets its own activity rate,
  measured from the leaderboard history. Teams that never moved stay put in the simulation.
- **The optimizer now beats every simple policy**, most clearly in the finals, and shorts help
  in downtrends. It also trades rarely (0.2 to 0.5 times per round), so fees stay small.
- **How solid is this?** A rerun one day later (fresh data, so every window shifted by about
  a day) gave Optimizer 40.7% vs cash 37.9% in the finals format: the overall edge of about
  3 points held. The downtrend column did not: shorts gave 35.6% vs cash 32.2% in that run,
  against 43.1% vs 37.9% here. Only about 59 rounds start in a downtrend, so those figures are
  +-6 points. Trust the overall numbers, not the downtrend split.
- **Caveat:** the field is our assumption, and ties at $1M count in our favor here. Ask the
  organizers how ties are ranked.

## 5. How the platform executes trades (live tests, Dec 5)

Tests on the practice platform with `python bot.py selftest --live` (practice balances do not
carry over to the competition):

- **Normal fills cost 0.04% to 0.10%** against Coinbase (6 of 8 test trades), far below the
  0.25% the app shows. Example: platform price $44,788.26, buy filled at $44,833.05 (+0.10%),
  sell at $44,754.10 (-0.08%).
- **The platform's price sometimes spikes about 1% above the market.** Two buys filled at
  $45,242 and $45,312 while BTC on Coinbase traded between $44,715 and $44,835 in that minute.
  Earlier a sell filled at $45,045, about 0.8% above the market (good for us that time). All
  spikes seen so far were upward: bad for buys, good for sells.
- **The exchangeRate limit is ignored.** Those bad buys were 1.1% worse than the limit we sent
  and still executed. The bot therefore checks the price itself before trading (PriceGuard).
- **Amounts are rounded down** to 0.00001 BTC and 0.0001 ETH.
- **The leaderboard history API only returns the top 5 teams**, so the bot records the full
  leaderboard itself.
- **Loans need a lowercase currency** (`eth`): uppercase made the platform compute a maximum loan
  of 0. The allowed loan is about 100% of the portfolio value.

**Price check (10 minutes, a sample every 5 seconds):** the platform was more than 0.3% away from
Coinbase 15% of the time for BTC (16 spikes) and 11% for ETH (10 spikes). Every spike was about
**+1.0% to +1.1% above the market, never below**, and each lasted less than one 5-second sample.
The median difference was +0.00%. It looks like a second price source with a steady premium.

What follows from it:
- An unguarded buy has about a 13% chance of paying 1% extra. The price guard checks right before
  each trade; a spike then has to start in the second before the fill, which we estimate at 1-2%.
- About 13% of valuation snapshots catch a spike, lifting every long team by about 1% for one
  snapshot. The position estimator now spots those snapshots (most long teams jump together while
  Coinbase did not move) and leaves them out of the fit.
- Spikes favor sells. Deliberately selling into spikes would be trading on a platform glitch: not
  built, and a question for the organizers.

**Short test:** borrowing 0.0141 ETH, selling, buying back and repaying worked end to end. No 2%
loan fee was charged (USD rose by the sale proceeds minus the normal trading cost). The 10% midnight
interest is not measured yet. Typical trading cost in the same run: 0.105% per trade.

**Leaderboard on Dec 5 (practice):** 36 of 41 teams sat at exactly $1,000,000, idle. Teams tied at
the same value are not ordered by name or id (probably registration order), and team names are not
unique (three names appear twice), so the bot identifies teams by id. Any trade leaves us a few
dollars below the idle wall, so a round with many idle teams is won by finishing even slightly
above $1,000,000.

**Valuation check (Dec 5, holding 11.23 BTC + $500k, no trades, 11 valuations 08:30-10:20 Polish
time):** 2 of 11 valuations priced BTC about 0.66% above Coinbase (08:40 and 09:00); the other 9
were within -0.15% to +0.05%. So the leaderboard itself uses the spiky price: the final valuation
has roughly a 15% chance per coin of crediting every holder about 0.7% times their share in that
coin. The optimizer now includes this when ranking (it matters near the $1M wall, where gaps can be
a few dollars).

Also seen: when a new valuation time appears, the live leaderboard keeps showing the previous
values for up to a minute. The recorder now waits for the new values instead of saving stale ones.

## 6. The lock-in strategy (Dec 5)

The practice leaderboard (36 of 41 teams idle at exactly $1M, ties ordered by registration)
changed the question from "which position" to "how do we finish above $1M". A price path touches a
level just above its start far more often than it finishes above it, so: hold ETH until our value
is $1M plus the cost of selling, then sit in cash for the rest of the round.

Backtest, 285 historical 5-day rounds, fee 0.2%, ties at $1M counted against us:

| Setup | Lock-in | Buy ETH and hold | Cash | Optimizer (hourly) |
|---|---|---|---|---|
| Mostly idle field (70% idle), top 20 of 60 | **89.5%** | 48.4% | 0% | 89.5% (143 rounds) |
| Mostly idle field, top 3 of 20 | **47.0%** | 38.6% | 0% | 44.1% (46.9% with shorts) |
| More active field (20% idle), top 20 of 60 | **46.3%** | 37.9% | 32.6% | 49.7% (143 rounds) |
| More active field, top 3 of 20 | **31.9%** | 24.2% | 0% | not run |

- Lock as soon as possible: a margin of one selling fee (0.25% over $1M) did best; waiting for a
  1-2% cushion dropped the top-20 rate from 90% to 67-75%. ETH beat BTC and 50/50 as the asset to
  hold, by 1-2 points (higher volatility touches the level sooner).
- A "dynamic" version that chased the current K-th best team and bought back in when overtaken did
  much worse (13.7% to 31.2% in three setups): mid-round leaders often fall back by the end.
- The optimizer, given lock-in plans and hourly decisions, came close but did not beat the plain
  rule. So `watch` uses the plain rule by default; the optimizer remains as an advisor and as
  `--strategy optimizer`.

## 7. Aiming higher: targets, CPPI, and going short (Dec 5)

Four simulated fields: mostly idle (70% idle), default (20% idle), competitive (10% idle, 15%
gamblers) and shorting (competitive, plus 30% teams that short: 10% hold a short, 20% switch long
and short with the 3-day trend). 285 rounds each, fee 0.2%, loan fee 0 (as measured), ties against us.

- **Higher lock targets and CPPI** (keep m times the profit above a floor invested after locking
  in): in the three fields without shorters, the lowest target (+0.25%) and no CPPI did best for
  both the top 20 and the top 3, even for the chance of 1st place. CPPI (m = 5, 10, 20) never helped.
- **With shorters in the field, low targets collapse** in the finals (1.1% chance of 1st at
  +0.25%), because in falling markets shorters end far above $1M.
- **Chasing short instead of long won everywhere.** Most teams are long, so the short is the
  contrarian extreme: when the market drops we reach the target while the crowd loses.

Finals, chance of 1st place (top 3 of 20):

| Strategy | Idle | Default | Competitive | Shorting | Worst | Average |
|---|---|---|---|---|---|---|
| Long lock +0.25% | 22.8% | 17.5% | 16.8% | 1.1% | 1.1% | 14.6% |
| Long lock +5% | 17.5% | 14.7% | 11.9% | 11.2% | 11.2% | 13.9% |
| Short lock +2% | 42.5% | 37.5% | 36.5% | 9.8% | 9.8% | 31.6% |
| **Short lock +5%** | 42.1% | 39.6% | 37.9% | 16.8% | **16.8%** | **34.1%** |

Elimination, chance of top 20 (of 60):

| Strategy | Idle | Default | Competitive | Shorting | Worst | Average |
|---|---|---|---|---|---|---|
| Long lock +0.25% | 89.5% | 46.3% | 44.9% | 49.5% | 44.9% | 57.5% |
| **Short lock +0.25%** | 87.4% | 55.4% | 55.1% | 56.8% | **55.1%** | **63.7%** |
| Short lock +1% | 74.4% | 56.1% | 55.4% | 59.3% | 55.4% | 61.3% |

Caveats: the fields are our assumptions (if most real teams short, the contrarian side is long);
shorts need loans to stay free (no loan fee seen in practice; the 10% midnight interest is avoided
by closing before 00:00 and reopening after, which costs about 0.4% a night in trading fees).

**Rerun with the measured loan fee (0.2%, so each nightly roll costs about 0.6%):** short still wins.
Finals chance of 1st: short +5% 31.9% average (worst field 14.7%), long +5% 13.9%. Elimination top 20:
short +0.25% 63.6% average (worst 55.1%), long +0.25% 57.7% (worst 44.9%).

## 8. Live short test findings (Dec 5, about 12:48 to 12:54 UTC)

- **Loan fee is about 0.2%** of the loan value, taken from USD when the loan opens (four loans of
  about $970k cost about $1,850 each; the $20 test lost $0.04). The app's "2%" is not what is charged.
- **The platform's price quote can be stuck.** It said ETH was about $1,383 while Coinbase traded
  $1,298 to $1,326 and our trades filled at about $1,305. Limits and sizes built from the quote were
  wrong: three sells were rejected ("Invalid exchange rate") and a buy-back bought 786 ETH for a
  741 ETH loan. The bot now values and sizes with Coinbase, builds limits from the safer of the two
  prices, retries rejected limits, repays a loan whose coins cannot be sold, and tops up buy-backs.
- **Price guard:** a gap above 2% is treated as a stale quote (trades fill at the market), not as a
  spike, so it does not block trading.

**The leaderboard ignores open loans (confirmed Dec 5).** With a short open, our account was listed
around $1.9M (the USD from selling borrowed ETH) while its real value was about $980k. This is a
platform bug: reported to the organizers, and not used. The bot decides on real value (debt
subtracted), closes shorts before every midnight (rounds end at 23:59:59, so no loan is open at the
final valuation) and opens nothing after a round ends. Expect other teams' leaderboard values to be
inflated while they have loans open.

## 9. Final targets for the short chase (fees 0.2%, loan fee 0.2%, 285 rounds per field)

Elimination, chance of top 20 (worst field / average over 4 fields): +0.25% 55.1% / 63.6%,
+0.5% 55.4% / 62.5%, +1% 54.0% / 59.8%, +1.5% 54.4% / 57.5%. Kept +0.25%.

Finals, chance of 1st / top 3 (average over 4 fields): +3% 33.8% / 47%, **+4% 34.2% / 45%**,
+5% 31.9% / 41%, +6% 31.9% / 41%, +8% 30.9% / 41%. Worst field for 1st: +4% 15.8%. Chose +4%.

## 10. Short-horizon edges and volatility forecasting (Dec 5)

**No short-horizon edge survives.** 451 hypotheses at horizons of 10 minutes to 48 hours, on
hourly data (Dec 2022 to Dec 2026) and a year of 5-minute candles: reversal or continuation after
large moves, time of day, weekday, weekend, funding times, the ETH/BTC ratio as a pair trade,
volatility regimes, breakouts, lead-lag. In-sample 15 had p < 0.05 (22.6 expected by chance);
none survived Holm or Benjamini-Hochberg. The 3 rules that made money in-sample all lost out of
sample (net t -1.5 to -0.6). Walk-forward selection lost money in every family except "buy BTC on
a new 168h high, hold 48h" (t 1.20, the known multi-day trend, not significant). The only robust
statistical effect (ETH/BTC 5-minute autocorrelation -0.04) is worth 1 to 2 bp per trade against
40 to 60 bp of pair costs. So the controller plans with no view on direction.

**Volatility is predictable, and it matters for the plan.**
- **Time of day:** quiet 03:00 to 11:00 UTC, peak 13:00 to 16:00 UTC (1.4 to 1.8 times the
  average); weekends about 0.7 times weekdays. The weekday shape is stable between the two halves
  of the data (correlation 0.81 to 0.87).
- **Forecast:** a log-HAR model (daily, weekly, monthly realized variance) with a leverage term,
  fit for each day ahead on deseasonalized returns, beat every EWMA out of sample (QLIKE 8 to 18%
  lower, better in 12 of 12 walk-forward folds). It is the only variant that stays calibrated
  after sharp drops (realized/forecast variance 1.10 vs 1.5 to 2.0 for the others), which is the
  market now. In `tradem/volatility.py`.
- **Tails:** hourly moves standardized by the forecast have excess kurtosis about 18, a Student t
  with about 2.9 degrees of freedom. Sums over 5 days are about 15% wider than independent hours
  imply. The controller uses t(3) moves and inflates multi-day volatility by that much.
- **Now (Dec 5, 17:00 UTC):** ETH volatility for the elimination round about 15% over the 5 days
  (7.4% a day falling to 6.4%), BTC 13%. BTC/ETH hourly correlation 0.90 over the last 30 days.

## 11. The Bellman controller vs chase-and-lock (Dec 5)

> **Read this with care:** the four fields below turned out far milder than the real teams. Against
> rivals modelled on the real ones, the controller reached the podium in 4% to 8% of rounds, no better
> than holding ETH. See [the README](../README.md#against-realistic-rivals) and
> [research/finals](../research/README.md).

`tradem/bellman.py` solves each round as a control problem by backward induction: state (hour,
our value, ETH log move since the solve, position held), positions short 97% / half short / cash /
half long / long ETH, costs (0.2% fee per traded weight, 0.2% loan fee on a new short, a nightly
roll of a short at 0.6%, buying back a short at the end), hourly ETH moves with fat tails and no
drift. The goal is P(our final value > the K-th best team's), where the K-th best team's value is
simulated from the field's estimated positions and trading rates, conditional on the ETH move.
Grid: 0.1% steps of value, half-sigma steps of the ETH move; a 120-hour plan solves in a few
seconds. Checks: against an idle $1M wall it reproduces chase-and-lock by itself, and simulating
its policy on random paths gives the win rate it predicted (93.5% vs 92.4%; 82.9% vs 84.2% against
a long field).

**Backtest:** 285 historical 5-day rounds, four simulated fields, ties against us, and this time
every short (ours and the field's) pays its nightly roll, and shorts are bought back at the end.
That costs the short chase much more than before (idle field 77.5% instead of 87.4%). The
controller re-plans every 24 hours from the field it can see (estimated weights with 10% error).

Elimination, chance of the top 20 of 60:

| Strategy | Idle | Default | Competitive | Shorting | Worst | Average |
|---|---|---|---|---|---|---|
| Cash | 0.0% | 33.0% | 42.1% | 35.1% | 0.0% | 27.6% |
| Short chase +0.25% | 77.5% | 50.9% | 50.2% | 54.7% | 50.2% | 58.3% |
| Long chase +0.25% | 89.5% | 45.3% | 44.9% | 51.2% | 44.9% | 57.7% |
| **Bellman** | **91.6%** | **62.5%** | **64.2%** | **64.6%** | **62.5%** | **70.7%** |

Finals (top 3 of 20):

| Finals, top 3 of 20 (chance of top 3 / of 1st) | Idle | Default | Competitive | Shorting | Average |
|---|---|---|---|---|---|
| Short chase +4% (old default) | 29.5% / 25.6% | 27.7% / 23.9% | 28.1% / 23.9% | 20.0% / 11.9% | 26.3% / 21.3% |
| Long chase +4% | 37.9% / 19.3% | 23.9% / 13.7% | 23.9% / 13.3% | 21.8% / 11.6% | 26.9% / 14.5% |
| Short chase +0.25% | 49.1% / 27.7% | 37.9% / 22.5% | 37.5% / 21.8% | 25.3% / 5.3% | 37.5% / 19.3% |
| **Bellman, goal top 3** | **57.9%** / 28.8% | **48.4%** / 27.7% | **45.6%** / 24.2% | **42.8%** / 19.3% | **48.7%** / 25.0% |
| **Bellman, goal 1st** | 45.3% / **35.8%** | 39.3% / **32.6%** | 36.5% / **31.6%** | 35.8% / **26.3%** | 39.2% / **31.6%** |

Every percentage is +-3 points (one standard error over 285 rounds); the differences between the
controller and the best chase (10 to 17 points in the elimination, 8 to 17 points of top-3 chance
in the finals) are well beyond that, in every field. The controller trades more (about 4 times a
round instead of 2), which its plan already pays for. The finals shorting-field run used t(3)
tails, the others t(4); a rerun with the final settings follows. Caveat: the fields are our
assumptions, and the controller's edge comes from reading the field, so it depends on the
leaderboard history being recorded (keep `watch` or `record` running).

**Update (Dec 7): loans in the final ranking.** The organizers confirmed that the final ranking
subtracts open loans (only the live leaderboard shows them without the debt). The bot now keeps a
short through a round's last 23:50 valuation and closes it at 23:52, and it reads the field with
loans subtracted: a jump of more than +25% between two 10-minute snapshots is a loan being taken
(market moves cannot do that), and the debt is tracked in ETH at each snapshot's price.
