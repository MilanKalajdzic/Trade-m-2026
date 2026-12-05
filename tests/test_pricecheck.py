from tradem.pricecheck import Sample, describe, episodes, run, summarize


def series(devs, coin="BTC", step=5.0):
    return [Sample(i * step, coin, 44_720.0 * (1 + d), 44_720.0) for i, d in enumerate(devs)]


def test_episodes_and_summary():
    xs = series([0, 0, 0.011, 0.012, 0, 0, 0.009, 0, -0.004, 0])
    up = episodes(xs, 0.003, True)
    assert [(round(start), round(dur)) for start, dur, _ in up] == [(10, 5), (30, 0)]
    r = summarize(xs)["BTC"]
    assert r["episodes_above"] == 2 and r["episodes_below"] == 1
    assert r["share_above"] == 0.3 and round(r["max_dev"], 3) == 0.012
    assert "2 spikes" in describe({"BTC": r})[1]


def test_run_samples_both_coins(tmp_path):
    class Platform:
        def rate(self, coin):
            return {"BTC": 45_242.0, "ETH": 1_400.0}[coin]
    t = [0.0]
    lines = []
    samples = run(Platform(), lambda c: {"BTC": 44_720.0, "ETH": 1_400.0}[c], minutes=0.25, interval_s=5,
                  path=str(tmp_path / "p.csv"), out=lines.append, clock=lambda: t[0],
                  sleep=lambda s: t.__setitem__(0, t[0] + s))
    assert len(samples) == 6 and any("+1.17%" in line for line in lines)
    assert (tmp_path / "p.csv").read_text().count("BTC") == 3
