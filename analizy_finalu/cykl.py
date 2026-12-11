import sys
from datetime import datetime, timezone, timedelta
import numpy as np
sys.path.insert(0, r"D:\Kariera\trading\Monte-Carlo-Casino-usprawnienia")
from tradem.config import ROUNDS
from tradem.exposure import parse_timeline
from tradem.history import load_history
from tradem.market import Coinbase, price_asof
LOG = r"D:\Kariera\trading\Monte-Carlo-Casino\logs\ranking_history.jsonl"
name, a, b = sys.argv[1], sys.argv[2], sys.argv[3]
t0 = datetime.fromisoformat(a).replace(tzinfo=timezone.utc); t1 = datetime.fromisoformat(b).replace(tzinfo=timezone.utc)
p = parse_timeline(load_history(LOG, t0, t1))
j = [k for k, t in enumerate(p.team_ids) if p.names[t] == name][0]
cb = Coinbase()
te, ce = cb.closes("ETH", t0 - timedelta(minutes=5), t1 + timedelta(minutes=5))
tb, cbb = cb.closes("BTC", t0 - timedelta(minutes=5), t1 + timedelta(minutes=5))
print(f"{'czas UTC':>9} {'wartosc':>12} {'zmiana':>9} {'ETH+60s':>9} {'BTC+60s':>9}")
prev = None
for t, v in zip(p.times, p.values[:, j]):
    if not np.isfinite(v):
        continue
    e = price_asof(te, ce, np.array([t + 60]), 600)[0]; bb = price_asof(tb, cbb, np.array([t + 60]), 600)[0]
    ch = f"{v - prev:+12,.0f}" if prev is not None else ""
    print(f"{datetime.fromtimestamp(t, tz=timezone.utc):%H:%M:%S} {v:>12,.0f} {ch:>12} {e:>9.2f} {bb:>9.0f}")
    prev = v
lo, hi = ce.min(), ce.max()
print(f"ETH w oknie: {lo:.2f} - {hi:.2f} ({hi / lo - 1:.2%})")
