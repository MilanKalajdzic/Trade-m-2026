# Lessons from Trade'M 2026

**Result:** 11th of 71 teams in the final (Dec 14 to 18, 2026). The elimination round was cancelled on
Dec 11 and every registered team played the final. The bot started on Monday at 08:31, bought ETH with
the whole account and held it to the end: see [the final, day by day](FINAL.md).

This list draws mostly on what we measured and fixed during the elimination and the preparation for the
final (see [RESEARCH.md](RESEARCH.md), [STRATEGY.md](STRATEGY.md) and [research/](../research/README.md)).

## 1. Measure the platform, do not trust its text

The web app showed a 0.25% fee and 10% loan interest at midnight. Measured on real fills and
loans: about 0.1% per trade (the platform's spread), a 0.2% loan fee, and 1% interest charged by
the server's nightly job at 00:00 UTC (01:00 Polish time). Our shorts were rolled at 23:40 and
00:10 Polish time, so they paid both the roll and the interest. Fees, loan fees and those charges
cost about 2.9% of our capital in the elimination.

**Next time:** on the first practice day, make small trades and a small loan held over a night,
and read the transaction and loan records to get the real costs and timings.

## 2. Test the edge cases before going live

When every position scored the same (a sure top 20 with too few teams visible), the tie went to
the first entry of the position list, a 97% short. It opened on the first morning of the real
round and cost about $1,900 in loan fee alone. One test with an empty field would have caught it.

**Next time:** test ties, an empty field, missing data and a field smaller than the goal rank
before the bot trades live; review every change on a branch first.

## 3. The leaderboard is not the ranking

The live leaderboard counted the cash from a short sale but not the coins owed, so teams with an
open loan looked up to about $1M richer. Until the bot subtracted those loans, it planned against
a cutoff that did not exist (on Dec 11 the 20th place looked $1,015,801; corrected, $1,002,101).

**Next time:** treat every number on a leaderboard as a measurement to check (loans, valuation
lag and haircut, ties) before a strategy relies on it.

## 4. Get the rules in writing early

Four details can each decide a podium: the one-trade rule (Regulations Sec. 4(4): no buy or sell
in the final means no prize), the round's time zone, which valuation counts as final, and how ties
are broken. Most of these were still unanswered the day before the final. Being on two teams
(Sec. 2(7)) disqualifies every team concerned.

**Next time:** send the questions to the organisers in writing in registration week, and encode
the answers (and the compliance trade) in the bot before the first round.

## 5. The podium is a variance draw

In the elimination, the loan-corrected podium made +15.6%, +11.7% and +9.9% while ETH moved
+0.5%; a field of independent random traders would have produced about the same top three. Our
simulated rivals put that bar about four times too low, so the controller locked in and played
safe when only a much bolder plan could reach the podium. Nothing we or published research
tested predicts the direction of BTC or ETH over hours to days after costs.

Tested again on a field rebuilt from the real teams, the controller reached the podium in 4% to 8%
of rounds, the same as simply holding ETH (6% to 7%) within the noise. The 49% podium chance in our
backtest measured how weak the simulated rivals were, not how strong the bot was. The final agreed: the
bot held ETH all week and finished where ETH took it, 11th, with the podium 4 points away.

**Next time:** calibrate the simulated field on real leaderboard data from day one, plan for the
real bar, and take full-size, contrarian risk early, when a gap can still be closed.

## 6. Operations matter as much as the model

The bot froze twice in one morning, most likely from a click in the PowerShell window (which puts
it in "Select" mode) or a sleeping laptop. A restart script once dropped its arguments and ran the
bot in advice-only mode, and two copies running at once would have traded the same account.

Our alarm was off when it mattered. The bot posts a Discord status every 4 hours, so that silence
means trouble, but once it moved to another computer no messages came at all, the final included. Most
likely the webhook was never copied: it sits in `.env`, which is kept out of git on purpose. The bot
gave no sign of it, because without a webhook it simply skips the message. So all through the final
silence meant nothing, and its position and odds, sent every 4 hours, reached nobody.

**Next time:** one machine and one copy (the `bot.lock` guard), sleep off, QuickEdit off, and a look
at the first lines after every restart (LIVE, the right round and goal). Test the alarm after every
move to a new machine: no trading until the "watch started" message has arrived (the bot now prints a
loud warning at startup when it cannot be delivered). Start it before the round opens, not eight hours
in. And have it save every plan to a file: we can show what it did in the final, but not why (it now
does, in `logs/plans.jsonl`).
