"""Czy zyski drużyny między znacznikami wyceny idą w parze z szybkimi ruchami rynku (opóźniony kurs platformy),
czy są od rynku niezależne (skoki kursu platformy, błąd)?
Dla każdego odstępu 10 min (wycena = znacznik + 60 s): zmiana wartości drużyny, ruch netto ETH i BTC,
największy ruch 1-minutowy w górę i w dół, długość ścieżki (suma |zwrotów 1-min|).
Użycie: python latencja.py <drużyna> <od ISO> <do ISO>"""
import sys
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, r"D:\Kariera\trading\Monte-Carlo-Casino-usprawnienia")
from tradem.exposure import parse_timeline
from tradem.history import load_history
from tradem.market import Coinbase

LOG = r"D:\Kariera\trading\Monte-Carlo-Casino\logs\ranking_history.jsonl"
name, a, b = sys.argv[1], sys.argv[2], sys.argv[3]
t0 = datetime.fromisoformat(a).replace(tzinfo=timezone.utc)
t1 = datetime.fromisoformat(b).replace(tzinfo=timezone.utc)
p = parse_timeline(load_history(LOG, t0, t1))
j = [k for k, t in enumerate(p.team_ids) if p.names[t] == name][0]
cb = Coinbase()
te, ce = cb.closes("ETH", t0 - timedelta(minutes=15), t1 + timedelta(minutes=15))
tb, cbt = cb.closes("BTC", t0 - timedelta(minutes=15), t1 + timedelta(minutes=15))


def feats(tt, cc, s, e):
    m = (tt >= s - 60) & (tt <= e)
    c = cc[m]
    if len(c) < 3:
        return np.nan, np.nan, np.nan, np.nan
    r = np.diff(np.log(c))
    return c[-1] / c[0] - 1, r.max(), r.min(), np.abs(r).sum()


v = p.values[:, j]
ok = np.where(np.isfinite(v))[0]
rows = []
for k0, k1 in zip(ok[:-1], ok[1:]):
    s, e = p.times[k0] + 60, p.times[k1] + 60
    dv = v[k1] - v[k0]
    if abs(dv) / v[k0] > 0.25:
        continue
    ne, ue, de, le = feats(te, ce, s, e)
    nb, ub, db, lb = feats(tb, cbt, s, e)
    rows.append((p.times[k1], dv, dv / v[k0], ne, ue, de, le, nb, ub, db, lb))
R = np.array(rows, float)
act = np.abs(R[:, 1]) >= 1.0
print(f"{name}: {len(R)} odstępów, aktywnych (wartość się zmieniła) {act.sum()}")
print(f"  średnia ścieżka ETH 1-min: aktywne {np.nanmean(R[act, 6]):.3%}, bez zmian {np.nanmean(R[~act, 6]):.3%}")
print(f"  średni największy skok 1-min w górę ETH: aktywne {np.nanmean(R[act, 4]):.3%}, bez zmian {np.nanmean(R[~act, 4]):.3%}")
print(f"  średni największy skok 1-min w górę BTC: aktywne {np.nanmean(R[act, 8]):.3%}, bez zmian {np.nanmean(R[~act, 8]):.3%}")
A = R[act]
for col, lab in ((3, "ruch netto ETH"), (7, "ruch netto BTC"), (4, "max 1-min w górę ETH"), (8, "max 1-min w górę BTC"),
                 (6, "ścieżka ETH"), (10, "ścieżka BTC")):
    okc = np.isfinite(A[:, col])
    if okc.sum() > 3:
        print(f"  korelacja zysku z: {lab:22s} {np.corrcoef(A[okc, 2], A[okc, col])[0, 1]:+.2f}")
print(f"{'czas UTC':>11} {'zmiana':>10} {'%':>7} {'ETH netto':>9} {'ETH max↑':>8} {'ETH max↓':>8} {'BTC netto':>9} {'BTC max↑':>8} {'BTC max↓':>8}")
for x in A:
    print(f"{datetime.fromtimestamp(x[0], tz=timezone.utc):%d.%m %H:%M} {x[1]:>+10,.0f} {x[2]:>+7.2%} {x[3]:>+9.2%} {x[4]:>+8.2%} "
          f"{x[5]:>+8.2%} {x[7]:>+9.2%} {x[8]:>+8.2%} {x[9]:>+8.2%}")
