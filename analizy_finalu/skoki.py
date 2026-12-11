import json, sys
from datetime import datetime, timezone
import numpy as np
sys.path.insert(0, r"D:\Kariera\trading\Monte-Carlo-Casino-usprawnienia")
from tradem.config import ROUNDS
from tradem.exposure import parse_timeline
from tradem.history import load_history
LOG = r"D:\Kariera\trading\Monte-Carlo-Casino\logs\ranking_history.jsonl"
p = parse_timeline(load_history(LOG, ROUNDS["elimination"]["start"], datetime(2026, 12, 11, 12, tzinfo=timezone.utc)))
for name in sys.argv[1:]:
    j = [k for k, t in enumerate(p.team_ids) if p.names[t] == name][0]
    v = p.values[:, j]
    ok = np.isfinite(v)
    r = np.diff(v[ok]) / v[ok][:-1]
    tt = p.times[ok]
    big = np.nonzero(np.abs(r) > 0.03)[0]
    print(f"== {name}: start {v[ok][0]:,.0f} koniec {v[ok][-1]:,.0f}, skoki > 3% miedzy zapisami: {len(big)}")
    for b in big[:12]:
        print(f"   {datetime.fromtimestamp(tt[b + 1], tz=timezone.utc):%d.%m %H:%M} UTC  {v[ok][b]:>12,.0f} -> {v[ok][b + 1]:>12,.0f}  ({r[b]:+.1%})")
