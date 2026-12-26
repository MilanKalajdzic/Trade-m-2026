# The final: last on Monday, 11th on Friday

Trade'M 2026 final, December 14 to 18. **We finished 11th of 71 teams at +2.7%.** The podium stood at
+7.8%, +7.2% and +6.7%.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="img/final-dark.svg">
  <img alt="Our account through the week. It buys ETH on Monday morning, is down 6.8% and last of 71 by Monday night, falls to about 12% down on Wednesday, recovers on Thursday and ends Friday up 2.7% in 11th place. The third best rival is between 3% and 7% up every night." src="img/final-light.svg">
</picture>

## What the bot did

It bought ETH with the whole account on Monday at 08:31 and held it until the end. No shorts, no loans,
no second thoughts: one small order of $20, one of $999,980 split into ten parts, and then nothing for
five days.

| End of day (23:50) | ETH since the round opened | Us | Our rank | Third best rival | Gap to the podium |
|---|---|---|---|---|---|
| Monday | -6.8% | -6.8% | 71 of 71 | +6.5% | 13.4 points |
| Tuesday | -5.0% | -5.5% | 67 | +3.1% | 8.6 points |
| Wednesday | -8.0% | -8.6% | 69 | +6.0% | 14.6 points |
| Thursday | +0.0% | -0.5% | 48 | +4.4% | 4.9 points |
| Friday | +3.5% | +2.7% | **11** | +6.7% | 4.0 points |

The worst moment was Wednesday afternoon, about 12% down. The week cost $1,000 in trading costs (0.10%)
and nothing in loans.

## What to make of it

- **The result was ETH's result.** $1M of ETH bought at 08:31 and left alone gives the same five day-end
  values to within 0.1 points. All the modelling ended in the position of its own benchmark, buy ETH and
  wait, and that is also what [our tests against realistic rivals](../README.md#against-realistic-rivals)
  said to expect: no measurable difference between the two.
- **Holding was the hard part.** Selling on Monday night, last of 71, would have locked in a loss of about 7%.
  A program has no trouble sitting that out. A person might.
- **Hardly anyone else was fully in ETH.** On Monday we had lost about what ETH had lost, and every other
  team had lost less. Against a field like that the controller's plan when behind is to go long, because it
  is the one bet the others do not have (the left map in the [README](../README.md#how-it-works)). That
  fits what it did, but the bot did not save its plans to a file at the time, so it is our reading, not a record.
- **The podium needed something else.** The third best rival was up every single night, including the two
  when ETH was down 7% and 8%, so whoever stood there was not simply holding ETH.
- **We started late.** The bot came online at 08:31, eight and a half hours into the round. ETH bought at
  the open would have made +3.3% instead of about +2.9%, far too little to change the podium.

## How sure the numbers are

The ranks come from the leaderboard our bot recorded every 10 minutes, with open loans subtracted the way
the organisers said the final ranking does it. The live board showed us 21st at the end: ten teams stood
above us only because it does not subtract loans. Rivals' loans are estimated to within about 0.3%, which
could move our place between 11th and 12th.

The table is the output of `python bot.py postmortem --round final`, run by Iwo on the logs of the bot
that played. The logs themselves stay private, because they contain account ids and other teams' names.
