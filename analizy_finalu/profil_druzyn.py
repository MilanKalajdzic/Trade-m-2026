"""Profil każdej drużyny z eliminacji: zwrot, zmienność względem ETH, średnia ekspozycja.

Czyta log rankingu bota zespołu (tylko odczyt) i publiczne ceny Coinbase. Wartości z odjętymi
pożyczkami (correct_loans z kopii). Zapisuje profile.json do dalszych symulacji (bez identyfikatorów:
nazwa drużyny i liczby).
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, r"D:\Kariera\trading\Monte-Carlo-Casino-usprawnienia")
from tradem import engine  # noqa: E402
from tradem.config import ROUNDS, START_VALUE, VALUATION_LAG_S  # noqa: E402
from tradem.exposure import correct_loans, parse_timeline  # noqa: E402
from tradem.history import load_history  # noqa: E402
from tradem.market import Coinbase  # noqa: E402

LOG = r"D:\Kariera\trading\Monte-Carlo-Casino\logs\ranking_history.jsonl"
TU = Path(__file__).parent
start = ROUNDS["elimination"]["start"]
end = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)

panel = parse_timeline(load_history(LOG, start, end))
cb = Coinbase()
at = {c: engine._prices_at(cb, c, panel.times + VALUATION_LAG_S, start - timedelta(days=1)) for c in ("BTC", "ETH")}
panel = correct_loans(panel, at["ETH"], start_value=START_VALUE)

# siatka godzinowa: ostatnia obserwacja w każdej godzinie
hour = (panel.times // 3600).astype(int)
last = np.r_[np.nonzero(np.diff(hour))[0], len(hour) - 1]
V = panel.values[last]
E, B = at["ETH"][last], at["BTC"][last]
re = np.diff(np.log(E))
rb = np.diff(np.log(B))
sig_e = re.std()
print(f"{len(last)} godzin, ETH {E[0]:.0f} -> {E[-1]:.0f}, zmiennosc ETH {sig_e * np.sqrt(24):.2%}/dzien")

rows = []
for j, tid in enumerate(panel.team_ids):
    v = V[:, j]
    ok = np.isfinite(v) & (v > 0)
    if ok.sum() < 24:
        continue
    vv = v[ok]
    r = np.diff(np.log(vv))
    m = re[ok[1:] & ok[:-1]] if False else np.diff(np.log(E[ok]))
    idle = bool(np.all(np.abs(vv - vv[0]) < 1.0))
    vol = r.std()
    beta = float(np.dot(r, m) / np.dot(m, m)) if np.dot(m, m) > 0 else 0.0
    corr = float(np.corrcoef(r, m)[0, 1]) if vol > 0 else 0.0
    # aktywność: ile razy znak 12-godzinnej bety zmienił się (z wartością bezwzględną > 0,3)
    signs = []
    for k in range(0, len(r) - 11, 6):
        mm, rr = m[k:k + 12], r[k:k + 12]
        bb = np.dot(rr, mm) / np.dot(mm, mm) if np.dot(mm, mm) > 0 else 0.0
        signs.append(0 if abs(bb) < 0.3 else int(np.sign(bb)))
    flips = sum(1 for a_, b_ in zip(signs, signs[1:]) if a_ and b_ and a_ != b_)
    mb = np.diff(np.log(B[ok]))
    X = np.c_[mb, m]
    coef, *_ = np.linalg.lstsq(X, r, rcond=None) if vol > 0 else (np.zeros(2), None, None, None)
    resid = r - X @ coef
    rows.append({"name": panel.names[tid], "b_btc": float(coef[0]), "b_eth": float(coef[1]),
                 "idio_ratio2": float(resid.std() / sig_e),
                 "ret": float(vv[-1] / START_VALUE - 1), "vol_ratio": float(vol / sig_e),
                 "beta": beta, "corr": corr, "flips": flips, "idle": idle,
                 "max_hour_move": float(np.max(np.abs(r))) if len(r) else 0.0})

rows.sort(key=lambda x: -x["ret"])
print(f"{'#':>2} {'zwrot':>8} {'zmienn/ETH':>11} {'beta':>6} {'korel':>6} {'zmiany':>7} {'max 1h':>7}  druzyna")
for i, x in enumerate(rows, 1):
    print(f"{i:>2} {x['ret']:>+8.1%} {x['vol_ratio']:>11.2f} {x['beta']:>+6.2f} {x['corr']:>+6.2f} {x['flips']:>7d}"
          f" {x['max_hour_move']:>7.1%}  {x['name'][:30]}{'  (bez ruchu)' if x['idle'] else ''}")
act = [x for x in rows if not x["idle"]]
vr = np.array([x["vol_ratio"] for x in act])
print(f"\naktywne {len(act)} z {len(rows)}; zmiennosc/ETH: mediana {np.median(vr):.2f}, "
      f"kwartyle {np.percentile(vr, 25):.2f}-{np.percentile(vr, 75):.2f}, max {vr.max():.2f}; "
      f"druzyn z >= 0,8: {(vr >= 0.8).sum()}, z >= 1,2: {(vr >= 1.2).sum()}")
(TU / "profile.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
