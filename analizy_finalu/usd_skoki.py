"""Zyski „z USD do USD”: drużyna stoi w gotówce przy dwóch kolejnych znacznikach wyceny (wartość bez zmian),
potem wartość skacze i znów stoi. Taki skok to wynik handlu w obie strony między znacznikami, bez ryzyka rynku
przy znacznikach. U uczciwego tradera te skoki mają średnio wynik ujemny (koszty) albo losowy.
Użycie: python usd_skoki.py [nazwa drużyny do szczegółów]"""
import sys
from datetime import datetime, timezone

import numpy as np

sys.path.insert(0, r"D:\Kariera\trading\Monte-Carlo-Casino-usprawnienia")
from tradem.exposure import parse_timeline
from tradem.history import load_history

LOG = r"D:\Kariera\trading\Monte-Carlo-Casino\logs\ranking_history.jsonl"
T0 = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 12, 11, 13, 0, tzinfo=timezone.utc)
FLAT = 1.0          # USD: wartość „stoi”
LOAN = 0.25         # większe skoki to pożyczki i spłaty, liczone osobno

p = parse_timeline(load_history(LOG, T0, T1))
V = p.values
rows = []
for j, tid in enumerate(p.team_ids):
    ok = np.where(np.isfinite(V[:, j]))[0]
    v = V[ok, j]
    t = p.times[ok]
    jumps = []
    for k in range(2, len(v) - 1):
        before = abs(v[k - 1] - v[k - 2]) < FLAT
        after = abs(v[k + 1] - v[k]) < FLAT
        d = v[k] - v[k - 1]
        if before and after and abs(d) >= FLAT:
            jumps.append((t[k], d, d / v[k - 1]))
    small = [x for x in jumps if abs(x[2]) < LOAN]
    pos = sum(x[1] for x in small if x[1] > 0)
    neg = sum(x[1] for x in small if x[1] < 0)
    flat_share = float(np.mean(np.abs(np.diff(v)) < FLAT)) if len(v) > 1 else 1.0
    rows.append((p.names[tid], len(small), sum(1 for x in small if x[1] > 0), pos, neg, flat_share, small))

rows.sort(key=lambda r: -(r[3] + r[4]))
print(f"{'drużyna':30s} {'skoki':>5} {'w górę':>6} {'suma +':>10} {'suma -':>10} {'netto':>10} {'stoi':>5}")
for name, n, up, pos, neg, fs, _ in rows:
    if n == 0:
        continue
    print(f"{name[:30]:30s} {n:>5} {up:>6} {pos:>10,.0f} {neg:>10,.0f} {pos + neg:>+10,.0f} {fs:>5.0%}")

if len(sys.argv) > 1:
    for name, n, up, pos, neg, fs, small in rows:
        if name == sys.argv[1]:
            for tt, d, r in small:
                print(f"  {datetime.fromtimestamp(tt, tz=timezone.utc):%d.%m %H:%M} {d:+12,.0f} {r:+7.3%}")
