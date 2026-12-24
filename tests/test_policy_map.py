import numpy as np

from tradem import bellman as B
from tradem.policy_map import LEGEND, policy_grid, text_map


def idle_plan():
    """Three idle rivals at $1M: anything above them is a sure top 1."""
    m = np.random.default_rng(0).normal(0.0, 0.03, 4000)
    return B.solve(1_000_000.0, 1500.0, 12, 0.01, m, np.full(4000, 1_000_000.0), current=2)


def test_map_shows_the_lock_in_above_the_wall_and_risk_below_it():
    grid = policy_grid(idle_plan(), [0.03, -0.01], range(12))
    assert grid.shape == (2, 12)
    assert np.all(grid[0] == 0.0)            # ahead of idle teams: cash, at every hour
    assert np.any(grid[1] != 0.0)            # behind them: a position


def test_text_map_has_a_row_per_value_and_a_legend():
    text = text_map(idle_plan(), [0.02, 0.0, -0.02])
    rows = text.splitlines()
    assert rows[0].startswith("  +2.0%") and set(rows[0].split()[1]) == {"."}
    assert LEGEND in text and "12h left" in text
