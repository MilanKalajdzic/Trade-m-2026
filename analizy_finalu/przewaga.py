"""Zysk niezależny od rynku: dla każdej drużyny regresja zmian wartości co 10 min na zwroty BTC i ETH
(Coinbase w chwili wyceny, znacznik + 60 s). Stała regresji = zysk na 10 min, którego ruch rynku nie tłumaczy.
Do tego test znaku: odstępy, w których rynek prawie stał (|ETH| i |BTC| < 0,10%), a wartość się zmieniła.
Pożyczki i spłaty (|zmiana| > 25%) pomijam. Wynik: tabela, plik przewaga.json."""
import json
import sys
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, r"D:\Kariera\trading\Monte-Carlo-Casino-usprawnienia")
from tradem.exposure import parse_timeline
from tradem.history import load_history
from tradem.market import Coinbase, price_asof

LOG = r"D:\Kariera\trading\Monte-Carlo-Casino\logs\ranking_history.jsonl"
T0 = datetime(2026, 12, 7, 0, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 12, 11, 13, 0, tzinfo=timezone.utc)
CALM = 0.001

p = parse_timeline(load_history(LOG, T0, T1))
cb = Coinbase()
te, ce = cb.closes("ETH", T0 - timedelta(minutes=10), T1 + timedelta(minutes=10))
tb, cbt = cb.closes("BTC", T0 - timedelta(minutes=10), T1 + timedelta(minutes=10))
E = price_asof(te, ce, p.times + 60, 600)
B = price_asof(tb, cbt, p.times + 60, 600)

rows = []
for j, tid in enumerate(p.team_ids):
    v = p.values[:, j]
    ok = np.isfinite(v[1:]) & np.isfinite(v[:-1]) & np.isfinite(E[1:]) & np.isfinite(E[:-1])
    r = np.where(ok, v[1:] / np.where(ok, v[:-1], 1.0) - 1.0, np.nan)
    rb = B[1:] / B[:-1] - 1.0
    re = E[1:] / E[:-1] - 1.0
    use = ok & (np.abs(r) < 0.25) & (np.abs(np.diff(p.times)) < 1500)
    y, X = r[use], np.c_[np.ones(use.sum()), rb[use], re[use]]
    if len(y) < 50 or np.all(np.abs(y) < 1e-9):
        continue
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    res = y - X @ coef
    s2 = res @ res / (len(y) - 3)
    se = np.sqrt(np.diag(s2 * np.linalg.inv(X.T @ X)))
    calm = use & (np.abs(rb) < CALM) & (np.abs(re) < CALM) & (np.abs(r) > 1e-7)
    up = int(np.sum(r[calm] > 0)); dn = int(np.sum(r[calm] < 0))
    big_calm = use & (np.abs(rb) < CALM) & (np.abs(re) < CALM) & (r > 0.002)
    rows.append({"name": p.names[tid], "a": float(coef[0]), "t": float(coef[0] / se[0]), "b_btc": float(coef[1]),
                 "b_eth": float(coef[2]), "n": int(len(y)), "calm_up": up, "calm_dn": dn,
                 "calm_big_up": int(big_calm.sum()), "calm_sum": float(np.sum(r[calm])),
                 "alpha_total": float(coef[0] * len(y))})

rows.sort(key=lambda x: -x["t"])
print(f"{'drużyna':30s} {'stała/10min':>11} {'t':>6} {'suma stałej':>11} {'bBTC':>6} {'bETH':>6} "
      f"{'spokój +/-':>10} {'>0,2%':>6} {'suma w spokoju':>14}")
for x in rows:
    print(f"{x['name'][:30]:30s} {x['a']:>+11.4%} {x['t']:>+6.1f} {x['alpha_total']:>+11.1%} {x['b_btc']:>+6.2f} "
          f"{x['b_eth']:>+6.2f} {x['calm_up']:>5}/{x['calm_dn']:<4} {x['calm_big_up']:>6} {x['calm_sum']:>+14.2%}")
json.dump(rows, open("przewaga.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
