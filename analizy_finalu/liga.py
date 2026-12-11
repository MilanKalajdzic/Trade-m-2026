"""Liga finału Trade'm: kontroler Bellmana z różnymi celami na polu wielkości prawdziwego finału.

Tylko offline: historyczne ceny Coinbase (godzinowe, 4 lata) i pole symulowane funkcjami bota
(`tradem.backtest`). Nic nie handluje i nie loguje się na platformę.

Użycie (z katalogu kopii bota, jej .venv):
    python liga.py pobierz
    python liga.py licz --mix elim --size 69 --shard 0 --shards 8 --policies B1,B3
    python liga.py raport
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

KOPIA = r"D:\Kariera\trading\Monte-Carlo-Casino-usprawnienia"
sys.path.insert(0, KOPIA)
from tradem import backtest as bt  # noqa: E402

TU = Path(__file__).parent
DANE = TU / "hourly_1460d.npz"
WYNIKI = TU / "wyniki"

# Pole podobne do eliminacji (67 drużyn, 11.12): 17 stało na 1 mln (25%), ok. 10 grało pożyczką (15%),
# reszta to trzymający monety i aktywni w różnym stopniu.
ELIM_MIX = [("cash", 0.25), ("short_eth", 0.07), ("trend_ls", 0.08), ("hodl_eth", 0.08), ("hodl_btc", 0.05),
            ("hodl_mix", 0.05), ("random_daily", 0.17), ("trend", 0.10), ("dip_buyer", 0.08), ("gambler", 0.07)]
# Pole skalibrowane na eliminacje (kalibracja.py): drużyny, które co kilka godzin losują pełną pozycję
# (long albo short, czasem z dźwignią), dają czołówkę niezależną od tego, gdzie ETH skończy.
FLIP_MIX = [("cash", 0.25), ("flipper", 0.25), ("lev_flipper", 0.05), ("short_eth", 0.05), ("trend_ls", 0.05),
            ("hodl_eth", 0.05), ("hodl_btc", 0.03), ("hodl_mix", 0.04), ("random_daily", 0.10), ("trend", 0.05),
            ("dip_buyer", 0.04), ("gambler", 0.04)]
_ORIG_FIELD_POLICY = bt.field_policy


def field_policy(kind, rng):
    if kind in ("flipper", "lev_flipper"):
        period = int(rng.integers(3, 13))
        offset = int(rng.integers(0, period))
        menu = [(0.0, 1.0), (0.0, -0.97), (1.0, 0.0), (0.0, 1.0), (0.0, -0.97)]
        if kind == "lev_flipper":
            menu += [(-0.97, 1.97), (-0.97, 1.97)]
        return lambda w, h, b: menu[int(rng.integers(0, len(menu)))] if h % period == offset else None
    return _ORIG_FIELD_POLICY(kind, rng)


bt.field_policy = field_policy        # make_field szuka field_policy w module backtest

# ---- Pole z profili prawdziwych drużyn z eliminacji (profile.json z profil_druzyn.py) ----
PROFILE = [x for x in json.loads((TU / "profile.json").read_text(encoding="utf-8")) if x["name"] != "Monte Carlo Casino"]
ELIM_H = 90.0           # godzin w logu eliminacji
DRIFT_SHRINK = 0.5      # prawdziwy dryf w finale: połowa nadwyżki z eliminacji


class ProfileTeam:
    """Drużyna z profilu: godzinowy zwrot = beta * ETH + szum własny + dryf (kierunek bety losowy)."""

    def __init__(self, prof, rng):
        self.prof = prof
        self.sign = 1.0 if rng.random() < 0.5 else -1.0
        self.beta = self.sign * abs(prof["beta"])
        self.idio_ratio = float(np.sqrt(max(prof["vol_ratio"] ** 2 - prof["beta"] ** 2, 0.0)))
        self.mu_elim = prof["ret"] / ELIM_H          # ETH w eliminacjach stał w miejscu (+0,5%)
        self.idle = prof["idle"]
        self.z = None
        self.rng = rng
        self.b_btc = self.sign * prof.get("b_btc", 0.0)
        self.b_eth = self.sign * prof.get("b_eth", prof["beta"])
        self.idio2 = prof.get("idio_ratio2", self.idio_ratio)

    def __call__(self, w, h, b):                      # nie używane: ścieżkę liczy run_field
        return None


def _sigma_h(w):
    i = w.offset
    r = np.diff(np.log(w.eth[max(i - 168, 0):i + 1]))
    return float(r.std()) if len(r) > 10 else 0.0065


_ORIG_RUN_FIELD = bt.run_field


def run_field(w, teams):
    pols = [pol for _, pol in teams]
    if not all(isinstance(x, ProfileTeam) for x in pols):
        return _ORIG_RUN_FIELD(w, teams)
    n, H = len(pols), bt.ROUND_H
    sig = _sigma_h(w)
    re = w.eth[w.offset + 1:w.offset + H + 1] / w.eth[w.offset:w.offset + H] - 1.0
    fv = np.full((H + 1, n), 1_000_000.0)
    fwb = np.zeros((H + 1, n))
    fwe = np.zeros((H + 1, n))
    rb = w.btc[w.offset + 1:w.offset + H + 1] / w.btc[w.offset:w.offset + H] - 1.0
    for j, t in enumerate(pols):
        if t.idle:
            continue
        eps = t.rng.standard_normal(H)
        if TWO_FACTOR:
            g = 1.0 + t.b_btc * rb + t.b_eth * re + t.idio2 * sig * eps + DRIFT_SHRINK * t.mu_elim
            fwb[:, j], fwe[:, j] = t.b_btc, t.b_eth
        else:
            g = 1.0 + t.beta * re + t.idio_ratio * sig * eps + DRIFT_SHRINK * t.mu_elim
            fwe[:, j] = t.beta
        fv[1:, j] = 1_000_000.0 * np.cumprod(np.maximum(g, 0.0))
    return fv, fwb, fwe


TWO_FACTOR = False


bt.run_field = run_field


_ORIG_FP2 = bt.field_policy


def field_policy2(kind, rng):
    if kind == "real":
        return ProfileTeam(PROFILE[int(rng.integers(0, len(PROFILE)))], rng)
    return _ORIG_FP2(kind, rng)


bt.field_policy = field_policy2
REAL_MIX = [("real", 1.0)]


class PriorBellman(bt.BellmanPolicy):
    """Bellman, który zna profile rywali z eliminacji: zmienność własną (szum niezależny od ETH)
    i dryf (cała nadwyżka z eliminacji, czyli dwa razy więcej niż prawdziwy w tej symulacji)."""

    def __init__(self, k, drift=True, coin="ETH", prior=True):
        super().__init__(k)
        self.use_drift = drift
        self.coin = coin
        self.prior = prior

    def _px(self, w, h):
        pb, pe = w.price(h)
        return pb if self.coin == "BTC" else pe

    def _w(self, book, w, h):
        pb, pe = w.price(h)
        wb, we = book.weights(pb, pe)
        return wb if self.coin == "BTC" else we

    def __call__(self, w, h, b):
        from tradem import bellman
        if self.plan is None or h - self.solved_h >= self.resolve_h:
            self._solve(w, h, b)
        pb, pe = w.price(h)
        current = bellman.nearest_position(self._w(b, w, h), self.exposures)
        j = self.plan.action(h - self.solved_h, b.value(pb, pe), self._px(w, h), current)
        if j == current:
            return None
        return (self.exposures[j], 0.0) if self.coin == "BTC" else (0.0, self.exposures[j])

    def prepare(self, w, field):
        super().prepare(w, field)
        self.teams = _LAST_TEAMS.get(int(w.start)) if self.prior else None

    def _solve(self, w, h, book):
        from tradem import bellman
        from tradem.tournament import Competitor, switch_rate
        from tradem.market import realized_stats
        pb, pe = w.price(h)
        i = w.offset + h
        n = self.fv.shape[1]
        noise = self.rng.normal(0.0, self.noise / np.sqrt(2), (n, 2))
        stats = realized_stats(w.btc[i - 168:i + 1], w.eth[i - 168:i + 1])
        horizon = bt.ROUND_H - h
        comps = []
        for j in range(n):
            static = bool(np.all(self.fv[: h + 1, j] == self.fv[0, j]))
            changes = int(np.sum(np.abs(np.diff(self.fwb[: h + 1, j])) + np.abs(np.diff(self.fwe[: h + 1, j])) > 0.05))
            nz = (0.0, 0.0) if static else noise[j]
            v = float(self.fv[h, j])
            idio = 0.0
            if self.teams is not None and not static:
                t = self.teams[j]
                idio = t.idio_ratio * stats.vol_eth_h
                if self.use_drift:
                    v *= 1.0 + t.mu_elim * horizon
            comps.append(Competitor(str(j), str(j), v, float(self.fwb[h, j] + nz[0]), float(self.fwe[h, j] + nz[1]),
                                    idio_vol_h=idio, switch_rate_h=switch_rate(changes, h, static),
                                    w_sd=0.0 if static else self.noise, wins_ties=self.ties))
        from tradem.tournament import simulate_field
        rb_s, re_s, finals = simulate_field(comps, horizon, stats, n_sims=self.n_sims,
                                            seed=int(self.rng.integers(1 << 31)))
        if self.coin == "BTC":
            sigma, mv = stats.vol_btc_h, rb_s
        else:
            sigma, mv = stats.vol_eth_h, re_s
        m = np.log1p(np.maximum(mv, -0.999))
        cut = -np.partition(-finals, self.k - 1, axis=1)[:, self.k - 1] if finals.shape[1] >= self.k else None
        rolls = [w.is_cet_midnight(h + s + 1) and h + s + 1 < bt.ROUND_H for s in range(horizon)]
        current = bellman.nearest_position(self._w(book, w, h), self.exposures)
        self.plan = bellman.solve(book.value(pb, pe), self._px(w, h), horizon, sigma, m, cut, current=current,
                                  exposures=self.exposures, roll_after=rolls, dx=self.dx, sticky=self.sticky, z=self.z)
        self.solved_h = h


_LAST_TEAMS = {}
_ORIG_MAKE_FIELD = bt.make_field


def make_field(n, rng, mix=None):
    teams = _ORIG_MAKE_FIELD(n, rng, mix)
    if teams and isinstance(teams[0][1], ProfileTeam):
        make_field.last = [pol for _, pol in teams]
    return teams


bt.make_field = make_field
_ORIG_LEAGUE_WINDOW = bt.league_window


def league_window(index):
    wins = bt._LEAGUE[0]
    make_field.last = None
    w = wins[index]
    # zbuduj pole raz, żeby PriorBellman znał profile tych samych drużyn (to samo ziarno co w league_window)
    rng = np.random.default_rng(bt._LEAGUE[4] + w.start)
    teams = _ORIG_MAKE_FIELD(bt._LEAGUE[2], rng, bt._LEAGUE[3])
    _LAST_TEAMS[int(w.start)] = [pol for _, pol in teams] if teams and isinstance(teams[0][1], ProfileTeam) else None
    out = _ORIG_LEAGUE_WINDOW(index)
    _LAST_TEAMS.pop(int(w.start), None)
    return out

MIXES = {"real": REAL_MIX, "real0": REAL_MIX, "real2": REAL_MIX, "flip": FLIP_MIX, "elim": ELIM_MIX, "default": bt.FIELD_MIX, "competitive": bt.COMPETITIVE_FIELD_MIX,
         "shorting": bt.SHORTING_FIELD_MIX, "idle": bt.IDLE_FIELD_MIX}


def polityki(nazwy):
    out = {}
    for n in nazwy:
        if n.startswith("B") and n[1:].isdigit():                 # B3 = Bellman z celem top 3
            k = int(n[1:])
            out[n] = (lambda k=k: bt.BellmanPolicy(k))
        elif n.startswith("A") and n[1:].isdigit():               # A3 = B3 ze starą siatką zakotwiczoną w 1 mln
            k = int(n[1:])
            out[n] = (lambda k=k: bt.BellmanPolicy(k, anchor_on_value=False))
        elif n.startswith("P") and n[1:].isdigit():               # P3 = Bellman top 3 z profilami rywali
            k = int(n[1:])
            out[n] = (lambda k=k: PriorBellman(k))
        elif n.startswith("R") and n[1:].isdigit():               # R3 = P3 grające BTC zamiast ETH
            k = int(n[1:])
            out[n] = (lambda k=k: PriorBellman(k, coin="BTC"))
        elif n.startswith("E") and n[1:].isdigit():               # E3 = B3 w tym samym kodzie co C3 (ETH)
            k = int(n[1:])
            out[n] = (lambda k=k: PriorBellman(k, coin="ETH", prior=False))
        elif n.startswith("C") and n[1:].isdigit():               # C3 = B3 grające BTC zamiast ETH
            k = int(n[1:])
            out[n] = (lambda k=k: PriorBellman(k, coin="BTC", prior=False))
        elif n == "longbtc":                                       # cały czas 100% BTC
            out[n] = lambda: (lambda w, h, b: (1.0, 0.0) if h == 0 else None)
        elif n.startswith("Q") and n[1:].isdigit():               # Q3 = jak P3, ale bez dryfu (tylko zmienność)
            k = int(n[1:])
            out[n] = (lambda k=k: PriorBellman(k, drift=False))
        elif n == "long":                                          # cały czas 100% ETH
            out[n] = lambda: (lambda w, h, b: (0.0, 1.0) if h == 0 else None)
        elif n == "short":                                         # cały czas short ETH (rolowany co noc)
            out[n] = lambda: (lambda w, h, b: (0.0, -0.97) if h == 0 else None)
        elif n == "trend":                                         # pełna pozycja w kierunku trendu 72 h
            def trend_pol(w, h, b):
                if h != 0:
                    return None
                i = w.offset
                return (0.0, 1.0) if w.eth[i] >= w.eth[i - 72] else (0.0, -0.97)
            out[n] = lambda: trend_pol
        elif n == "cash":
            out[n] = lambda: (lambda w, h, b: None)
        elif n.startswith("L") and n[1:].isdigit():               # L3 = Bellman top 3 z longiem z dźwignią
            k = int(n[1:])
            out[n] = (lambda k=k: LeveredBellman(k))
        else:
            raise SystemExit(f"nieznana polityka {n}")
    return out


class LeveredBellman(bt.BellmanPolicy):
    """Bellman z dodatkową pozycją: pożyczka BTC (0,97 portfela) sprzedana, za całość ETH (1,97).
    Model Bellmana widzi ją jako 1,97 ETH (bez BTC); wynik liczy prawdziwa księga z krótkim BTC."""

    def __init__(self, k):
        super().__init__(k, exposures=(-0.97, -0.5, 0.0, 0.5, 1.0, 1.97))

    def __call__(self, w, h, b):
        from tradem import bellman
        if self.plan is None or h - self.solved_h >= self.resolve_h:
            self._solve(w, h, b)
        pb, pe = w.price(h)
        wb, we = b.weights(pb, pe)
        current = 5 if we > 1.5 else bellman.nearest_position(we, self.exposures[:5])
        j = self.plan.action(h - self.solved_h, b.value(pb, pe), pe, current)
        if j == current:
            return None
        return (-0.97, 1.97) if j == 5 else (0.0, self.exposures[j])

    def _solve(self, w, h, book):
        pb, pe = w.price(h)
        wb, we = book.weights(pb, pe)
        if we > 1.5:                       # nearest_position nie zna pozycji 5: podaj ją wprost
            from tradem import bellman
            orig = bellman.nearest_position
            bellman.nearest_position = lambda x, ex: 5 if x > 1.5 else orig(x, ex)
            try:
                super()._solve(w, h, book)
            finally:
                bellman.nearest_position = orig
        else:
            super()._solve(w, h, book)


def pobierz():
    from tradem.market import Coinbase, fetch_hourly
    t, btc, eth = fetch_hourly(Coinbase(), 1460)
    np.savez(DANE, t=t, btc=btc, eth=eth)
    print(f"zapisano {len(t)} godzin")


def licz(a):
    d = np.load(DANE)
    wins = bt.windows(d["t"], d["btc"], d["eth"], a.stride)
    pol = polityki(a.policies.split(","))
    global DRIFT_SHRINK, TWO_FACTOR
    if a.mix == "real0":                     # rywale bez dryfu: nadwyżka z eliminacji była szczęściem
        DRIFT_SHRINK = 0.0
    if a.mix == "real2":                     # rywale z ekspozycją na BTC i ETH (regresja na obie monety)
        TWO_FACTOR = True
    bt._LEAGUE = (wins, pol, a.size, MIXES[a.mix], a.seed)
    WYNIKI.mkdir(exist_ok=True)
    out = WYNIKI / f"{a.mix}_n{a.size}_{a.policies.replace(',', '-')}_s{a.shard}of{a.shards}.jsonl"
    done = set()
    if out.exists():
        done = {json.loads(x)["i"] for x in out.read_text().splitlines() if x.strip()}
    idx = [i for i in range(len(wins)) if i % a.shards == a.shard and i not in done][: a.limit]
    t0 = time.time()
    with open(out, "a") as fh:
        for n, i in enumerate(idx, 1):
            row = league_window(i)
            w = wins[i]
            fh.write(json.dumps({"i": i, "start": int(w.start), "trend": float(w.start_score()),
                                 "eth5d": float(w.eth[w.offset + bt.ROUND_H] / w.eth[w.offset] - 1),
                                 "res": {k: [int(v[0]), float(v[1]), int(v[2])] for k, v in row.items()}}) + "\n")
            fh.flush()
            if a.verbose:
                print(f"{n}/{len(idx)} okno {i}: {row}  ({time.time() - t0:.0f} s)", flush=True)
    print(f"gotowe: {len(idx)} okien, {time.time() - t0:.0f} s -> {out.name}")


def raport(a):
    rows = {}
    for f in sorted(WYNIKI.glob("*.jsonl")):
        key = f.name.split("_s")[0]
        for x in f.read_text().splitlines():
            if x.strip():
                r = json.loads(x)
                rows.setdefault(key, {})[r["i"]] = r
    for key, rr in rows.items():
        names = sorted({n for r in rr.values() for n in r["res"]})
        n = len(rr)
        print(f"\n== {key}: {n} rund")
        print(f"{'polityka':<10}{'P(top3)':>9}{'P(1.)':>8}{'P(top10)':>10}{'sr. zwrot':>11}{'transakcje':>12}")
        for name in names:
            ranks = np.array([r["res"][name][0] for r in rr.values() if name in r["res"]])
            rets = np.array([r["res"][name][1] for r in rr.values() if name in r["res"]])
            tr = np.array([r["res"][name][2] for r in rr.values() if name in r["res"]])
            print(f"{name:<10}{np.mean(ranks <= 3):>9.1%}{np.mean(ranks == 1):>8.1%}{np.mean(ranks <= 10):>10.1%}"
                  f"{np.mean(rets):>11.2%}{np.mean(tr):>12.1f}")
        base = "B3" if "B3" in names else names[0]
        for b_ in names:
            if b_ == base:
                continue
            common = [r for r in rr.values() if base in r["res"] and b_ in r["res"]]
            d = np.array([(r["res"][b_][0] <= 3) - (r["res"][base][0] <= 3) for r in common], float)
            if len(d) > 1:
                print(f"  {b_} - {base}: P(top3) {d.mean():+.1%} +- {d.std(ddof=1) / np.sqrt(len(d)):.1%} (pary)")
        print(f"  blad standardowy pojedynczego P: +-{np.sqrt(0.25 / max(n, 1)):.1%}")


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pobierz")
    lc = sub.add_parser("licz")
    lc.add_argument("--mix", default="elim", choices=list(MIXES))
    lc.add_argument("--size", type=int, default=69, help="liczba rywali (bez nas)")
    lc.add_argument("--policies", default="B1,B3")
    lc.add_argument("--shard", type=int, default=0)
    lc.add_argument("--shards", type=int, default=1)
    lc.add_argument("--stride", type=int, default=120)
    lc.add_argument("--seed", type=int, default=1)
    lc.add_argument("--limit", type=int, default=None)
    lc.add_argument("--verbose", action="store_true")
    sub.add_parser("raport")
    a = p.parse_args()
    {"pobierz": lambda: pobierz(), "licz": lambda: licz(a), "raport": lambda: raport(a)}[a.cmd]()


if __name__ == "__main__":
    main()
