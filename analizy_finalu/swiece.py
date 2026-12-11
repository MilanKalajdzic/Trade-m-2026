"""Świece 1-min platformy (Polygon, wszystkie giełdy) wobec świec Coinbase z 7–11.12 i wobec zysków drużyn.
Nadwyżka maksimum = max platformy / max Coinbase − 1 (wydruki ponad rynkiem), niedobór minimum = min platformy /
min Coinbase − 1 (wydruki pod rynkiem). Potem dla odstępów 10 min z zyskiem drużyny: największa nadwyżka
i niedobór w odstępie. Użycie: python swiece.py [drużyna]"""
import glob
import json
import sys
import time
from datetime import datetime, timezone

import numpy as np
import requests

sys.path.insert(0, r"D:\Kariera\trading\Monte-Carlo-Casino-usprawnienia")
from tradem.exposure import parse_timeline
from tradem.history import load_history

KURSY = str(__import__("pathlib").Path(__file__).parent / "kursy")
LOG = r"D:\Kariera\trading\Monte-Carlo-Casino\logs\ranking_history.jsonl"
T0 = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 12, 11, 13, 0, tzinfo=timezone.utc)
TEAM = sys.argv[1] if len(sys.argv) > 1 else "TrenchGoys"


def platforma(coin):
    rows = {}
    for f in sorted(glob.glob(f"{KURSY}\\historia_{coin}_*.json")):
        for r in json.load(open(f))["rates"]["results"]:
            rows[int(r["t"] // 1000)] = (r["o"], r["h"], r["l"], r["c"], r["vw"], r["n"])
    return rows


def coinbase(coin):
    rows = {}
    s = requests.Session()
    t = int(T0.timestamp())
    end = int(T1.timestamp())
    while t < end:
        t1 = min(t + 300 * 60, end)
        r = s.get(f"https://api.exchange.coinbase.com/products/{coin}-USD/candles",
                  params={"granularity": 60, "start": datetime.fromtimestamp(t, timezone.utc).isoformat(),
                          "end": datetime.fromtimestamp(t1, timezone.utc).isoformat()}, timeout=10)
        for row in r.json():                       # [time, low, high, open, close, volume]
            rows[int(row[0])] = (row[3], row[2], row[1], row[4])
        t = t1
        time.sleep(0.15)
    return rows


out = {}
for coin in ("BTC", "ETH"):
    P, C = platforma(coin), coinbase(coin)
    ts = np.array(sorted(set(P) & set(C)))
    ph = np.array([P[t][1] for t in ts]); pl = np.array([P[t][2] for t in ts])
    pc = np.array([P[t][3] for t in ts]); po = np.array([P[t][0] for t in ts])
    ch = np.array([C[t][1] for t in ts]); cl = np.array([C[t][2] for t in ts]); cc = np.array([C[t][3] for t in ts])
    up = ph / ch - 1.0
    dn = pl / cl - 1.0
    close_dev = pc / cc - 1.0
    print(f"\n{coin}: {len(ts)} minut wspólnych (platforma {len(P)}, Coinbase {len(C)})")
    for lab, x in (("max platformy / max Coinbase", up), ("min platformy / min Coinbase", dn),
                   ("zamknięcie platformy / Coinbase", close_dev)):
        q = np.percentile(x, [1, 5, 25, 50, 75, 95, 99])
        print(f"  {lab:32s} " + " ".join(f"{v:+.3%}" for v in q) + f"   (centyle 1/5/25/50/75/95/99)")
    for thr in (0.003, 0.005, 0.008, 0.01, 0.02):
        print(f"  minut z max platformy > Coinbase o {thr:.1%}: {np.mean(up > thr):6.1%}   "
              f"z min platformy < Coinbase o {thr:.1%}: {np.mean(dn < -thr):6.1%}")
    big = np.argsort(-np.abs(close_dev))[:5]
    for k in big:
        print(f"  największe odchylenie zamknięcia: {datetime.fromtimestamp(ts[k], timezone.utc):%d.%m %H:%M} "
              f"{close_dev[k]:+.2%} (platforma {pc[k]:.2f}, Coinbase {cc[k]:.2f})")
    out[coin] = (ts, up, dn, close_dev)

# zyski drużyny wobec odchyleń w tym samym odstępie
p = parse_timeline(load_history(LOG, T0, T1))
j = [k for k, t in enumerate(p.team_ids) if p.names[t] == TEAM][0]
v = p.values[:, j]
ok = np.where(np.isfinite(v))[0]
print(f"\n{TEAM}: odstępy ze zmianą wartości i największe odchylenia kursu platformy w odstępie (od wyceny do wyceny)")
print(f"{'czas UTC':>11} {'zmiana %':>9} {'BTC max↑':>9} {'BTC min↓':>9} {'ETH max↑':>9} {'ETH min↓':>9}")
act, rest = [], []
for k0, k1 in zip(ok[:-1], ok[1:]):
    dv = v[k1] / v[k0] - 1.0
    s, e = p.times[k0] + 60, p.times[k1] + 60
    f = []
    for coin in ("BTC", "ETH"):
        ts, up, dn, _ = out[coin]
        m = (ts >= s - 60) & (ts < e)
        f += [up[m].max() if m.any() else np.nan, dn[m].min() if m.any() else np.nan]
    if abs(dv) > 0.25:
        continue
    (act if abs(v[k1] - v[k0]) >= 1.0 else rest).append([dv] + f)
    if abs(v[k1] - v[k0]) >= 1.0:
        print(f"{datetime.fromtimestamp(p.times[k1], timezone.utc):%d.%m %H:%M} {dv:>+9.2%} " + " ".join(f"{x:>+9.2%}" for x in f))
A, R = np.array(act), np.array(rest)
print(f"\nśrednio w odstępach z handlem ({len(A)}): BTC max↑ {np.nanmean(A[:, 1]):+.2%}, ETH max↑ {np.nanmean(A[:, 3]):+.2%}, "
      f"BTC min↓ {np.nanmean(A[:, 2]):+.2%}, ETH min↓ {np.nanmean(A[:, 4]):+.2%}")
print(f"średnio w odstępach bez zmian ({len(R)}): BTC max↑ {np.nanmean(R[:, 1]):+.2%}, ETH max↑ {np.nanmean(R[:, 3]):+.2%}, "
      f"BTC min↓ {np.nanmean(R[:, 2]):+.2%}, ETH min↓ {np.nanmean(R[:, 4]):+.2%}")
best = np.nanmax(A[:, [1, 3]], axis=1)
okk = np.isfinite(best)
print(f"korelacja zysku z największą nadwyżką maksimum w odstępie: {np.corrcoef(A[okk, 0], best[okk])[0, 1]:+.2f}")
