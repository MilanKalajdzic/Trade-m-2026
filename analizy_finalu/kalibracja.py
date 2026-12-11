"""Który model pola przypomina eliminacje? Próg 3. i 1. miejsca w polu symulowanym wobec ruchu ETH.

Prawdziwy punkt: eliminacje 7.12 00:00 CET - 11.12 08:40 UTC (ranking z odjętymi pożyczkami, sprawdz_pole.py):
1. +27,0%, 2. +11,7%, 3. +9,9% (pole 67 drużyn, 17 bez ruchu).
"""
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, r"D:\Kariera\trading\Monte-Carlo-Casino-usprawnienia")
from tradem import backtest as bt  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
from liga import MIXES  # noqa: E402

d = np.load(Path(__file__).parent / "hourly_1460d.npz")
t, btc, eth = d["t"], d["btc"], d["eth"]
t0 = datetime(2026, 12, 6, 23, 0, tzinfo=timezone.utc).timestamp()
t1 = datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc).timestamp()
i0, i1 = int(np.searchsorted(t, t0)), int(np.searchsorted(t, t1))
print(f"eliminacje: ETH {eth[i0]:.0f} -> {eth[i1]:.0f} ({eth[i1] / eth[i0] - 1:+.1%}), "
      f"BTC {btc[i0]:.0f} -> {btc[i1]:.0f} ({btc[i1] / btc[i0] - 1:+.1%}), {i1 - i0} h")
r = np.log(eth[i0 + 1:i1 + 1] / eth[i0:i1])
print(f"zmiennosc ETH w eliminacjach: {r.std() * np.sqrt(24):.2%} dziennie; "
      f"4 lata: {np.std(np.diff(np.log(eth))) * np.sqrt(24):.2%}")

wins = bt.windows(t, btc, eth, 120)
for name in sys.argv[1:] or ("elim", "default", "competitive", "shorting"):
    rows = []
    for w in wins:
        rng = np.random.default_rng(1 + w.start)
        fv, fwb, fwe = bt.run_field(w, bt.make_field(69, rng, MIXES[name]))
        v = np.sort(fv[-1])[::-1] / 1e6 - 1
        rows.append((w.eth[w.offset + bt.ROUND_H] / w.eth[w.offset] - 1, v[0], v[2], v[9]))
    a = np.array(rows)
    near = np.abs(a[:, 0] - (eth[i1] / eth[i0] - 1)) < 0.03          # rundy z podobnym ruchem ETH
    print(f"{name:<12} wszystkie: 1. {np.median(a[:, 1]):+.1%}  3. {np.median(a[:, 2]):+.1%}  10. {np.median(a[:, 3]):+.1%}"
          f" | ruch ETH jak w eliminacjach ({near.sum()} rund): 1. {np.median(a[near, 1]):+.1%}  "
          f"3. {np.median(a[near, 2]):+.1%}  10. {np.median(a[near, 3]):+.1%}")
