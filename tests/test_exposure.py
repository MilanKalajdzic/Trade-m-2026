import numpy as np

from tradem.exposure import estimate_exposures, parse_timeline

TRUE = {"cash": (0.0, 0.0), "btc": (1.0, 0.0), "eth": (0.0, 1.0), "mix": (0.3, 0.5), "short": (-0.5, 0.0)}


def synthetic(T=40, seed=1, noise=2e-5):
    rng = np.random.default_rng(seed)
    cov = np.array([[1.0, 0.85], [0.85, 1.0]]) * 0.003 ** 2   # 10-minute returns
    r = rng.multivariate_normal([0, 0], cov, size=T - 1)
    btc = 52000 * np.concatenate([[1], np.cumprod(1 + r[:, 0])])
    eth = 2450 * np.concatenate([[1], np.cumprod(1 + r[:, 1])])
    times = 1_765_000_000 + 600.0 * np.arange(T)
    timeline = []
    values = {k: 1_000_000.0 for k in TRUE}
    for t in range(T):
        if t > 0:
            for k, (wb, we) in TRUE.items():
                values[k] *= 1 + wb * r[t - 1, 0] + we * r[t - 1, 1] + rng.normal(0, noise) * (k != "cash")
            values["mix"] *= (1 - 0.0025) if t == 20 else 1  # one trade: fee jump
        timeline.append({
            "createdAt": f"{np.datetime64(int(times[t]), 's')}Z",
            "snapshot": [{"id": k, "name": k.upper(), "latestBaseCurrencyBalance": str(v)} for k, v in values.items()],
        })
    return timeline, btc, eth


def test_parse_timeline_builds_time_by_team_matrix():
    timeline = [
        {"createdAt": "2026-12-07T00:10:00.000Z", "snapshot": [{"id": "a", "name": "A", "latestBaseCurrencyBalance": "1000000"}]},
        {"createdAt": "2026-12-07T00:00:00.000Z", "snapshot": [{"id": "a", "name": "A", "latestBaseCurrencyBalance": "999000"},
                                                             {"id": "b", "name": "B", "latestBaseCurrencyBalance": "1001000"}]},
    ]
    panel = parse_timeline(timeline)
    assert panel.team_ids == ["a", "b"]
    assert panel.times[0] < panel.times[1]          # sorted even if the API is not
    assert panel.values[0].tolist() == [999000.0, 1001000.0]
    assert panel.values[1, 0] == 1000000.0 and np.isnan(panel.values[1, 1])
    assert panel.names == {"a": "A", "b": "B"}


def test_recovers_known_exposures():
    timeline, btc, eth = synthetic()
    panel = parse_timeline(timeline)
    est = {e.team_id: e for e in estimate_exposures(panel, btc, eth)}
    for team, (wb, we) in TRUE.items():
        e = est[team]
        assert abs(e.total - (wb + we)) < 0.06, (team, e)
        assert abs(e.w_btc - wb) < 0.3 and abs(e.w_eth - we) < 0.3, (team, e)
    assert est["cash"].w_btc == 0 and est["cash"].w_eth == 0


def test_btc_eth_split_is_found_when_data_allows():
    timeline, btc, eth = synthetic(T=60, noise=0.0)
    est = {e.team_id: e for e in estimate_exposures(parse_timeline(timeline), btc, eth, window=59)}
    assert est["btc"].w_btc > 0.8 and est["eth"].w_eth > 0.8


def test_recent_switch_is_flagged_and_used():
    rng = np.random.default_rng(5)
    T = 37
    cov = np.array([[1.0, 0.85], [0.85, 1.0]]) * 0.003 ** 2
    r = rng.multivariate_normal([0, 0], cov, size=T - 1)
    btc = 52000 * np.concatenate([[1], np.cumprod(1 + r[:, 0])])
    eth = 2450 * np.concatenate([[1], np.cumprod(1 + r[:, 1])])
    v = [1_000_000.0]
    for k in range(T - 1):
        w_eth = 1.0 if k >= T - 1 - 6 else 0.0      # cash for 5 hours, all in ETH for the last hour
        v.append(v[-1] * (1 + w_eth * r[k, 1]))
    timeline = [{"createdAt": f"{np.datetime64(1_765_000_000 + 600 * t, 's')}Z",
                 "snapshot": [{"id": "x", "name": "X", "latestBaseCurrencyBalance": v[t]}]} for t in range(T)]
    e = estimate_exposures(parse_timeline(timeline), btc, eth)[0]
    assert e.total < 0.7                  # the long fit still remembers the cash period
    assert abs(e.recent_total - 1.0) < 0.15
    assert e.moved
    assert abs(sum(e.current_weights()) - 1.0) < 0.15


def test_idle_teams_and_trade_counts():
    timeline, btc, eth = synthetic()
    est = {e.team_id: e for e in estimate_exposures(parse_timeline(timeline), btc, eth)}
    assert est["cash"].static and est["cash"].changes == 0 and est["cash"].w_sd == 0.0
    assert not est["btc"].static and est["btc"].changes == 0 and est["btc"].w_sd < 0.15
    rng = np.random.default_rng(9)
    r = rng.multivariate_normal([0, 0], np.array([[1, 0.85], [0.85, 1]]) * 0.003 ** 2, size=36)
    b = 52000 * np.concatenate([[1], np.cumprod(1 + r[:, 0])])
    e = 2450 * np.concatenate([[1], np.cumprod(1 + r[:, 1])])
    v = [1e6]
    for k in range(36):                          # flips between cash and all-in BTC every 2 hours
        w = 1.0 if (k // 12) % 2 else 0.0
        v.append(v[-1] * (1 + w * r[k, 0]))
    tl = [{"createdAt": f"{np.datetime64(1_765_000_000 + 600 * t, 's')}Z",
           "snapshot": [{"id": "flip", "name": "F", "latestBaseCurrencyBalance": v[t]}]} for t in range(37)]
    flip = estimate_exposures(parse_timeline(tl), b, e)[0]
    assert flip.changes >= 2 and not flip.static


def test_too_little_history_gives_nan():
    timeline, btc, eth = synthetic(T=4)
    est = estimate_exposures(parse_timeline(timeline), btc, eth, min_obs=6)
    assert all(np.isnan(e.w_btc) for e in est)
    assert all(e.value > 0 for e in est)


def test_sorted_by_value():
    timeline, btc, eth = synthetic()
    est = estimate_exposures(parse_timeline(timeline), btc, eth)
    values = [e.value for e in est]
    assert values == sorted(values, reverse=True)


def test_platform_price_spikes_at_snapshots_are_filtered_out():
    """Snapshot 20 is valued with the platform price 1.05% above the market (as seen live)."""
    rng = np.random.default_rng(4)
    T = 37
    cov = np.array([[1.0, 0.85], [0.85, 1.0]]) * 0.003 ** 2
    r = rng.multivariate_normal([0, 0], cov, size=T - 1)
    btc = 44_800 * np.concatenate([[1], np.cumprod(1 + r[:, 0])])
    eth = 1_410 * np.concatenate([[1], np.cumprod(1 + r[:, 1])])
    teams = {f"long{i}": (1.0, 0.0) for i in range(4)} | {f"eth{i}": (0.0, 1.0) for i in range(3)} | \
            {f"half{i}": (0.25, 0.25) for i in range(2)} | {f"idle{i}": (0.0, 0.0) for i in range(3)}
    timeline = []
    for t in range(T):
        snap = []
        for name, (wb, we) in teams.items():
            v = 1_000_000 * (1 + wb * (btc[t] / btc[0] - 1) + we * (eth[t] / eth[0] - 1))
            if t == 20:
                v *= 1 + 0.0105 * (wb + we)          # spiked valuation
            snap.append({"id": name, "name": name, "latestBaseCurrencyBalance": v})
        timeline.append({"createdAt": f"{np.datetime64(1_765_000_000 + 600 * t, 's')}Z", "snapshot": snap})
    panel = parse_timeline(timeline)
    from tradem.exposure import spiked_intervals
    first = estimate_exposures(panel, btc, eth, spike_filter=False)
    flags = spiked_intervals(panel, btc[1:] / btc[:-1] - 1, eth[1:] / eth[:-1] - 1, first)
    assert list(np.flatnonzero(flags)) == [19, 20]
    est = {e.team_id: e for e in estimate_exposures(panel, btc, eth)}
    for name, (wb, we) in teams.items():
        assert abs(est[name].total - (wb + we)) < 0.03, (name, est[name].total)
        assert est[name].changes == 0, name                # a spike is not a trade
