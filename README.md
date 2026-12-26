# Monte Carlo Casino

**A tournament-optimal crypto trading bot, built by team Monte Carlo Casino for the Trade'M 2026
student competition.**
It does not try to predict the market. It solves the competition itself: a dynamic-programming
controller that reads the live leaderboard and holds whichever position gives the best chance of
finishing on top.

![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
[![tests](https://github.com/MilanKalajdzic/Trade-m-2026/actions/workflows/tests.yml/badge.svg)](https://github.com/MilanKalajdzic/Trade-m-2026/actions/workflows/tests.yml)
![Dependencies](https://img.shields.io/badge/dependencies-numpy%20%7C%20requests-informational)
![Result](https://img.shields.io/badge/Trade%27M%202026-11th%20of%2071-8a2be2)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](LICENSE)

| | |
|---|---|
| **The game** | 5-day rounds, $1,000,000 of virtual USD, only BTC and ETH, shorts through coin loans, ranked only by final portfolio value against 70 other teams. |
| **The insight** | No short-horizon price signal survived out of sample (451 hypotheses tested), so the edge has to come from the tournament: maximise the chance of a top rank, not the expected profit. |
| **The engine** | A Bellman controller: backward induction over (hour, our value, ETH move, position), where the bar to beat is simulated from every rival's estimated position on the live leaderboard. |
| **The evidence** | Mixed. Against mild simulated rivals it clearly beat every simpler strategy we tried (podium in 49% of 285 rounds instead of 37%). Against rivals modelled on the real teams it did [no better than holding ETH](#against-realistic-rivals). |
| **The result** | 11th of 71 teams in the final (Dec 14-18, 2026), after being [last on the first night](docs/FINAL.md). |

## How it works

```mermaid
flowchart LR
    API[Trade'M platform<br/>wallets, loans, trades] --> ACC[Account and<br/>measured costs]
    LB[Leaderboard<br/>every 10 min] --> FIELD[Field estimator<br/>rival exposures, loans, idle teams]
    MKT[Coinbase / Kraken<br/>prices] --> VOL[Volatility forecast<br/>HAR, time of day, events]
    FIELD --> CUT[Monte Carlo cutoff<br/>K-th best final value<br/>given the ETH move]
    VOL --> CUT
    CUT --> DP[Bellman controller<br/>backward induction]
    VOL --> DP
    ACC --> DP
    DP --> EXEC[Execution<br/>price guard, chunking,<br/>loans, nightly roll]
    EXEC --> API
    EXEC -.-> OPS[Safety guards and<br/>Discord status]
```

Every 15 minutes the bot rebuilds its picture of the field and solves a plan for the rest of the
round (about 5 seconds for 150 hours, in plain numpy). Every minute it looks up the action for the
state it is in and trades if the plan says so.

### The Bellman controller

The state is the hour $t$, our log value $v$, ETH's log move since the solve $m$, and the
position held $j$, an ETH weight from the menu $\{-0.97, -0.5, 0, 0.5, 1\}$ (negative means a short
with a coin loan). Working backwards from the end of the round:

```math
U_t(v, m, j) = \max_{j'} \; \mathbb{E}\Big[\, U_{t+1}\big(v + \log(1 - c_{j \to j'}) + \log(1 + e_{j'}\,(e^{\Delta m} - 1)) - r_t(j'),\; m + \Delta m,\; j'\big) \Big]
```

```math
U_T(v, m, j) = \Pr\big(C_T < e^{\,v - \kappa_j} \;\big|\; m_T = m\big)
```

- $c_{j \to j'}$ is the cost of switching: 0.1% of the weight traded, plus the 0.2% loan fee for a new short.
- $r_t(j')$ is the nightly roll of a short (closed before the platform's interest job, reopened after it).
- $\kappa_j$ is the cost of buying back a short at the end.
- $\Delta m$ is an hourly ETH move from a Student-t with 3 degrees of freedom, scaled by the hour's volatility forecast and tilted to a martingale (no view on direction).
- $C_T$ is the K-th best final value among the rivals. It is simulated from each team's estimated BTC/ETH exposure and how often it trades, conditioned on the ETH move, so the controller knows where the bar will be if ETH rises or falls.

Nobody told it how to play. These maps show what it worked out by itself, for every account value
and every hour of a round:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/policy-dark.png">
  <img alt="Two maps of the controller's choice by account value and day. Against teams that never trade it goes long while below $1M and sits in cash above it. Against teams that hold crypto it shorts ETH when behind, copies them with a half long when ahead, and opens no new short in the hours before each night's loan charge." src="docs/img/policy-light.png">
</picture>

- **Against idle teams** (left) it takes risk until it is above $1M, then locks in and sits in cash.
- **Against teams that hold crypto** (right) it bets against them when behind, because holding the
  same coins can never catch them up, and copies them when ahead, so the market cannot take the
  lead away.
- **The grey gaps between the red blocks** are the evenings: opening a short just before the
  nightly loan charge is money wasted, so it waits until the charge has passed.
- **The grey corner at the bottom right** is where it is too late to catch up.

Simulating the policy on random paths reproduces the win rate the plan predicts (93.5% predicted
vs 92.4% simulated against an idle field, 82.9% vs 84.2% against a long field).

## Evidence

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/backtest-dark.svg">
  <img alt="Dumbbell chart: in four simulated fields the Bellman controller beats the best chase-and-lock variant, both for qualifying from the elimination and for reaching the podium in the final." src="docs/img/backtest-light.svg">
</picture>

Each round replays real BTC and ETH prices from 2022 to 2026 against a simulated field of student
strategies (idle teams, buy and hold, trend followers, dip buyers, gamblers, shorters). Ties count
against us and every short pays its nightly roll. The same numbers as a table:

| Field | Qualify (top 20 of 60): best chase | Bellman | Podium (top 3 of 20): best chase | Bellman |
|---|---|---|---|---|
| Idle | 89.5% | **91.6%** | 49.1% | **57.9%** |
| Default | 50.9% | **62.5%** | 37.9% | **48.4%** |
| Competitive | 50.2% | **64.2%** | 37.5% | **45.6%** |
| Shorting | 54.7% | **64.6%** | 25.3% | **42.8%** |

### Against realistic rivals

Those rivals were too easy. In the elimination the real podium made 10% to 16% in five days while
ETH went nowhere, about four times the bar the simulated fields set. So we rebuilt the field from
the 66 real teams' results and ran the same 285 rounds again, three ways, playing for the top 3:

| Chance of the top 3 of 67 | Controller | Just holding ETH | Difference |
|---|---|---|---|
| Rivals keep half of the edge they showed in the elimination | 3.9% | 5.6% | -1.8 ± 1.6 points |
| That edge was luck | 8.1% | 6.0% | +2.1 ± 2.1 points |
| They keep half of it, and hold BTC as well as ETH | 4.6% | 6.7% | -2.1 ± 1.8 points |

A team picked at random has 4.5%. (We expected 67 teams in the final; 71 played.) On average over the three fields the difference is
-0.6 ± 1.5 points: **against realistic opponents we cannot show that the controller beats buying ETH
and waiting.** We found out days before the final. Giving the controller a better model of its rivals
did not clearly help either. Details: [research](research/README.md) and [Lessons](docs/LESSONS.md).

## Research highlights

- **No short-horizon edge.** 451 hypotheses at 10 minutes to 48 hours (large-move reversal,
  time of day, weekends, the ETH/BTC ratio, volatility regimes, breakouts, lead-lag), on 4 years of
  hourly and a year of 5-minute data. None survived multiple-testing correction or out-of-sample
  checks after costs.
- **Volatility is predictable.** A log-HAR model with a leverage term beat every EWMA out of
  sample in 12 of 12 walk-forward folds. Hourly volatility runs 1.4 to 1.8 times the average at the
  US open and about 0.7 times on weekends, and standardized moves fit a Student-t with about 2.9
  degrees of freedom. All of it feeds the controller ([`tradem/volatility.py`](tradem/volatility.py)).
- **The platform, measured.** A 0.1% spread per trade, a 0.2% loan fee, 1% loan interest charged
  by a nightly job at 00:00 UTC, valuations at the Coinbase price about 60 seconds after each stamp
  times 0.999, and a leaderboard that ignores open loans. The app's own texts said 0.25% and 10%.
- **Tournament theory.** Browne's goal-reaching problem, capped bold play and contest theory
  (Gaba, Tsetlin and Winkler; Seel and Strack; Basak and Makarov) all point the same way: when 1
  team in 67 wins, raise variance and lower correlation with the leaders while behind, and copy
  them once ahead. The controller does this by construction.

Full write-ups: [docs/RESEARCH.md](docs/RESEARCH.md) (methods and numbers) and
[docs/STRATEGY.md](docs/STRATEGY.md) (how the bot plays).

## Engineering

- **Offline tests** (302, run on Linux and Windows for every push) against a fake platform that answers like the real one: trade planning,
  shorts and the nightly roll, exposure estimation and loan correction, the solver, the live
  decision rules, safety guards and the backtest harness.
- **Safe by default.** Dry run unless `--live`, a `STOP` file kill switch, a price guard that
  compares every order with Coinbase (Kraken as backup) and waits out the platform's price spikes,
  order splitting, and a daily trade budget.
- **Built to run unattended for a week.** Auto-restart scripts, a lock against two live copies,
  guards for repeated errors and runaway trading, a check of our value against the platform's,
  detection of a frozen loop, an automatic move from the elimination to the final, and a Discord
  status every 4 hours.
- **Rules as code.** The competition requires at least one trade in the final to keep a prize, so
  the bot makes a token trade if its plan has not traded three hours into a round.
- **Minimal stack.** Python with `numpy` and `requests`; the dynamic program, the Monte Carlo
  field model and the volatility forecaster are written from scratch.

## Repository

```text
bot.py                  command line: status, field, advise, watch, league, selftest, ...
tradem/
  bellman.py            the Bellman controller and its live decision rules
  tournament.py         Monte Carlo field simulation and rank optimizer
  exposure.py           rival exposures and open loans from the leaderboard history
  volatility.py         HAR volatility forecast with time-of-day profile and fat tails
  backtest.py           historical rounds against simulated fields (the "league")
  shorts.py             loans: open, buy back, repay, nightly roll timing
  execution.py          price guard, fills, retries
  executor.py           orders from target weights, chunking, budget, kill switch
  guards.py             unattended-running guards
  client.py, engine.py  platform API client and account / field assembly
  planlog.py            what the controller wanted and why, saved at every re-plan
  policy_map.py         the maps above, as text for the demo
  postmortem.py         a publishable report of a round from the bot's logs
tests/                  302 tests, offline
docs/                   strategy, research, lessons, operations manual, charts
research/               experiments and platform measurements (guide in English, notes in Polish)
```

## Try it

```bash
git clone https://github.com/MilanKalajdzic/Trade-m-2026
cd Trade-m-2026
pip install -r requirements.txt
python -m pytest                 # 302 tests, offline
python bot.py demo               # the controller against 30 fake teams on live prices, with its map
python bot.py league             # the controller vs simpler strategies on 285 historical rounds
```

Running it against the platform (login, commands, safety, running 24/7) is covered in the
[operations manual](docs/OPERATIONS.md).

## Results and lessons

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/final-dark.svg">
  <img alt="Our account in the final: last of 71 on Monday night at 6.8% down, about 12% down on Wednesday, 11th on Friday at 2.7% up." src="docs/img/final-light.svg">
</picture>

We finished **11th of 71 teams** in the final at +2.7%, 4 points short of the podium. The bot put
everything into ETH on Monday morning, was last of 71 that night, and held on through a 12% loss
while ETH came back. [The final, day by day](docs/FINAL.md) has the whole story.

The elimination round was cancelled, so every registered team played the final. The six lessons we
took away, each with the numbers behind it, are in [docs/LESSONS.md](docs/LESSONS.md). In short:
measure the platform instead of trusting its texts, test the edge cases before going live, treat the leaderboard as a measurement,
get the rules in writing, calibrate the simulated rivals on real data, and treat operations as
seriously as the model.

**Fair play.** We found that the live leaderboard ignored open loans and that the platform
accepted a second loan despite its one-loan rule. We reported the leaderboard issue to the
organisers and used neither.

## Team

**Monte Carlo Casino**

- Milan Kalajdzić
- Iwo Wiszejko
- Filip Banaś

Built for Trade'M 2026, a student crypto trading competition run by COMMON Polska with the
University of Warsaw and IBM Poland. This is an educational project traded with virtual money;
nothing here is financial advice. Released under the [MIT License](LICENSE).
