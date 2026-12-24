"""Analiza próbek kursu platformy (kursy_platformy.py): odchylenie lastTrade.p od Coinbase i Kraken,
wg monety i numeru giełdy (x), częstość, wielkość, kierunek i czas trwania odchyleń."""
import glob
import json
from collections import Counter, defaultdict

import numpy as np

pliki = sorted(glob.glob(str(__import__("pathlib").Path(__file__).parent / "kursy" / "probki_*.jsonl")))
R = [json.loads(l) for f in pliki for l in open(f, encoding="utf-8") if l.strip()]
print(f"próbek: {len(R)}, z błędem: {sum('blad' in r for r in R)}")
for coin in ("BTC", "ETH"):
    rows = [r for r in R if r["coin"] == coin and r.get("p") and r.get("cb")]
    if not rows:
        continue
    dev = np.array([r["p"] / r["cb"] - 1 for r in rows])
    devk = np.array([r["p"] / r["kr"] - 1 if r.get("kr") else np.nan for r in rows])
    age = np.array([r["t"] - r["t_trade"] / 1000 if r.get("t_trade") else np.nan for r in rows])
    print(f"\n{coin}: {len(rows)} próbek; odchylenie od Coinbase: centyle 1/5/50/95/99 "
          + " ".join(f"{x:+.3%}" for x in np.percentile(dev, [1, 5, 50, 95, 99]))
          + f"; od Kraken mediana {np.nanmedian(devk):+.3%}")
    print(f"  wiek ostatniej transakcji (s): mediana {np.nanmedian(age):.1f}, 95% {np.nanpercentile(age, 95):.1f}, max {np.nanmax(age):.1f}")
    for thr in (0.001, 0.002, 0.003, 0.005, 0.01):
        print(f"  |odchylenie| > {thr:.1%}: {np.mean(np.abs(dev) > thr):6.1%}  (w górę {np.mean(dev > thr):6.1%}, w dół {np.mean(dev < -thr):6.1%})")
    by = defaultdict(list)
    for r, d in zip(rows, dev):
        by[r.get("x")].append(d)
    print("  giełda (x): udział próbek, mediana odchylenia, udział > +0,2%")
    for x, ds in sorted(by.items(), key=lambda kv: -len(kv[1])):
        ds = np.array(ds)
        print(f"    x={x}: {len(ds) / len(rows):6.1%}  {np.median(ds):+.3%}  {np.mean(ds > 0.002):6.1%}")
    # czas trwania odchyleń > 0,2% (kolejne próbki tej monety co ok. 2 s)
    runs, cur = [], 0
    for d in dev:
        if d > 0.002:
            cur += 1
        elif cur:
            runs.append(cur); cur = 0
    if runs:
        c = Counter(runs)
        print(f"  serie odchyleń > +0,2% (liczba kolejnych próbek co ~2 s): {dict(sorted(c.items()))}")
    big = sorted(zip(dev, rows), key=lambda z: -abs(z[0]))[:5]
    for d, r in big:
        print(f"  największe: {d:+.3%} x={r.get('x')} rozmiar {r.get('s')} wiek {r['t'] - r['t_trade'] / 1000:.1f}s")
