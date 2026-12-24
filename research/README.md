# Research notes

Iwo Wiszejko's working notes and experiments from the competition week (Dec 11-12, 2026): what the
platform really does, how good the real teams were, and whether our bot could reach the podium
against them. **The notes are in Polish**; this page says in English what is where and what came out.
Rival teams are anonymised as Team 01 to Team 66.

## What came out

| Question | Answer | Where |
|---|---|---|
| Are our simulated rivals realistic? | No. The real third place made +9.9% while ETH stood still; the simulated one about +2.5%. | [DZIENNIK.md](finals/DZIENNIK.md), section 1 |
| Can the controller reach the podium against realistic rivals? | 4% to 8% of rounds, about the same as holding ETH (6% to 7%) or as chance (4.5%). | section 4 |
| Play for 1st place or for the top 3? | No measurable difference against realistic rivals. | section 4 |
| Does a leveraged long help? | No, 6 to 11 points worse: the nightly loan costs eat it. | section 4 |
| ETH or BTC? | ETH: +2.5 to +3.9 points of podium chance. | section 6 |
| What does a loan cost overnight? | 1% of the debt, added at 00:00 UTC. The site says 0.05% a day, its admin panel 10%. | [platform/anomalie.md](platform/anomalie.md) |
| What price do trades and valuations use? | The last trade on any of 4 exchanges, 0.1% spread each way; valuations at Coinbase about 60 s after the stamp, times 0.999. | [platform/anomalie.md](platform/anomalie.md) |

## What is where

- [`USPRAWNIENIA.md`](USPRAWNIENIA.md): the list of 23 improvements made to the bot before the final, and why.
- `platform/`: how the competition platform behaves.
  - `katalog_api.md`: every endpoint, observed behaviour, contradictions, open questions.
  - `aplikacja_webowa.md`: what the public web app's code says about fees, loans and server jobs.
  - `anomalie.md`: measurements on our own logs.
- `finals/`: experiments for the final.
  - `DZIENNIK.md`: the experiment log, with a hypothesis, result and conclusion for each.
  - `liga.py`: the league. Replays 285 historical rounds against simulated fields.
  - `kalibracja.py`: compares simulated fields with the real one.
  - `profil_druzyn.py`, `przewaga.py`, `skoki.py`, `cykl.py`, `usd_skoki.py`, `latencja.py`, `swiece.py`: profiles of the real teams and where their gains came from.
  - `kursy_platformy.py`, `probki.py`: sampling the platform's price against Coinbase and Kraken.
  - `wyniki/`: raw league results, one line per round. `kursy/`: recorded prices. `profile.json`, `przewaga.json`: team profiles.

## Running it

From the repository root, with `pip install -r requirements.txt` done:

```bash
python research/finals/liga.py raport      # summary tables from the stored results (seconds)
python research/finals/kalibracja.py elim  # one simulated field against ETH's move (seconds)
python research/finals/probki.py           # platform price against the market
```

The scripts about real teams need the bot's recorded leaderboard, which is not published because
it holds the other teams' names. They say so if it is missing.
