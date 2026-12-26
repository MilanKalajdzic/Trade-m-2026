"""Draw the README's charts, each in a light and a dark version.

policy-*.png: what the Bellman controller does for every account value and hour of a 5-day round,
solved here from scratch against two made-up fields of 66 rivals (see policy_fields).
final-*.svg: our week in the final. Day-end values and ranks from `python bot.py postmortem`, the
line between them from Coinbase's ETH price (final_eth.csv), because the account was all ETH.
backtest-*.svg: the league results. Numbers: docs/RESEARCH.md section 11 (285 historical 5-day rounds per simulated field, ties counted
against us, every short paying its nightly roll). "Best chase-and-lock" is the best of the chase
variants in each field. Run from the repo root (needs matplotlib, not a bot dependency):

    pip install matplotlib
    python docs/img/make_charts.py
"""
from __future__ import annotations

import functools
import os
import sys

import matplotlib
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

matplotlib.use("Agg")
matplotlib.rcParams["svg.hashsalt"] = "trade-m-2026"      # same input, same file
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import BoundaryNorm, ListedColormap  # noqa: E402

from tradem import bellman  # noqa: E402
from tradem.config import ROUNDS  # noqa: E402
from tradem.market import MarketStats  # noqa: E402
from tradem.policy_map import policy_grid  # noqa: E402
from tradem.tournament import Competitor  # noqa: E402

FIELDS = ["Idle", "Default", "Competitive", "Shorting"]
PANELS = [
    ("Elimination: chance of the top 20 (of 60)",
     {"chase": [89.5, 50.9, 50.2, 54.7], "bellman": [91.6, 62.5, 64.2, 64.6]}),
    ("Final: chance of the top 3 (of 20)",
     {"chase": [49.1, 37.9, 37.5, 25.3], "bellman": [57.9, 48.4, 45.6, 42.8]}),
]
# Reference palette (dataviz skill), slots 1 and 2, validated for both modes.
THEMES = {
    "light": {"bellman": "#257de0", "chase": "#f47230", "text": "#191919", "muted": "#666666",
              "grid": "#e6e6e6", "link": "#b3b3b3", "surface": "#ffffff"},
    "dark": {"bellman": "#338ced", "chase": "#e76624", "text": "#efefef", "muted": "#9c9c9c",
             "grid": "#30363d", "link": "#5a5a5a", "surface": "#0d1117"},
}


# Short to long, with a neutral middle for cash (the palette's diverging pair, two steps an arm).
POLICY_COLORS = {"light": ["#dc3c3d", "#f0a5a3", "#efefef", "#9dc8f7", "#2370cd"],
                 "dark": ["#eb6263", "#7d2f30", "#30363d", "#1b4f8f", "#338ced"]}
HOURS, GOAL = 120, 3
GAINS = np.arange(-0.10, 0.1001, 0.002)
FONTS = ["Segoe UI", "Helvetica", "Arial", "Liberation Sans", "DejaVu Sans"]


def policy_fields() -> list[tuple[str, list[Competitor], list[tuple[float, float, str]]]]:
    """Two fields of 66 teams, all at $1M: (title, rivals, labels at (hour, gain in %))."""
    def team(i: int, wb: float, we: float) -> Competitor:
        idle = wb == we == 0.0
        return Competitor(str(i), str(i), 1_000_000.0, wb, we, switch_rate_h=0.0 if idle else 0.01,
                          w_sd=0.0 if idle else 0.1, wins_ties=True)
    rng = np.random.default_rng(3)
    longs = []
    for i in range(66):                         # three in four hold crypto, mostly ETH; the rest are idle
        wb, we = (0.0, 0.0) if i % 4 == 0 else (rng.uniform(0.0, 0.5), rng.uniform(0.3, 0.9))
        total = max(wb + we, 1.0)
        longs.append(team(i, wb / total, we / total))
    return [("Against teams that never trade", [team(i, 0.0, 0.0) for i in range(66)],
             [(60, 5.5, "ahead: lock in, stay in cash"), (60, -6.5, "behind: go long")]),
            ("Against teams that hold crypto", longs,
             [(60, 6.1, "ahead: copy them"), (60, 1.6, "in between: wait"), (38, -5.5, "behind: bet against them")])]


@functools.lru_cache(maxsize=None)
def policy_maps() -> list[tuple[str, np.ndarray, list, int]]:
    """(title, position index for every gain and hour, labels, teams), one per field."""
    stats = MarketStats(0.0075, 0.0095, 0.88)             # ETH about 4.7% a day, typical of December 2026
    rnd = ROUNDS["final"]
    sigma, rolls = bellman.step_inputs(rnd["start"], HOURS, stats.vol_eth_h, rnd["end"], events=())
    out = []
    for title, rivals, labels in policy_fields():
        m, cut = bellman.cutoff_samples(rivals, GOAL, HOURS, stats, n_sims=20_000)
        plan = bellman.solve(1_000_000.0, 1500.0, HOURS, sigma, m, cut, current=2, roll_after=rolls, dm_per_sigma=0.5)
        out.append((title, np.vectorize(bellman.EXPOSURES.index)(policy_grid(plan, GAINS, range(HOURS))), labels,
                    len(rivals) + 1))
    return out


def draw_policy(mode: str, path: str) -> None:
    c, colors = THEMES[mode], POLICY_COLORS[mode]
    plt.rcParams.update({"svg.fonttype": "none", "font.family": "sans-serif",
                         "font.sans-serif": FONTS, "font.size": 11})
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.3), sharey=True)
    fig.patch.set_alpha(0.0)
    norm = BoundaryNorm(np.arange(-0.5, 5.5), 5)
    for ax, (title, index, labels, teams) in zip(axes, policy_maps()):
        ax.pcolormesh(np.arange(HOURS + 1), np.append(GAINS - 0.001, GAINS[-1] + 0.001) * 100, index,
                      cmap=ListedColormap(colors), norm=norm)
        ax.axhline(0, color=c["muted"], lw=1, ls=(0, (4, 3)))
        for x, y, text in labels:
            ax.text(x, y, text, ha="center", va="center", color=c["text"], fontsize=10.5,
                    bbox={"boxstyle": "round,pad=0.35", "fc": c["surface"], "ec": "none", "alpha": 0.92})
        ax.set_title(title, loc="left", color=c["text"], fontsize=11.5, pad=8)
        ax.set_xticks([12, 36, 60, 84, 108])
        ax.set_xticklabels([f"Day {d}" for d in range(1, 6)], color=c["muted"], fontsize=9.5)
        for d in (24, 48, 72, 96):
            ax.axvline(d, color=c["surface"], lw=1, alpha=0.6)
        ax.set_yticks([-10, -5, 0, 5, 10])
        ax.set_yticklabels(["-10%", "-5%", "$1M", "+5%", "+10%"], color=c["muted"], fontsize=9.5)
        ax.tick_params(length=0)
        for side in ax.spines.values():
            side.set_visible(False)
    axes[0].set_ylabel("Our account value", color=c["text"], fontsize=10.5)
    handles = [plt.Rectangle((0, 0), 1, 1, fc=k, ec=c["link"], lw=0.5) for k in colors]
    fig.legend(handles, ["Short ETH", "Half short", "Cash", "Half long", "Long ETH"], loc="upper left", ncol=5,
               frameon=False, labelcolor=c["text"], bbox_to_anchor=(0.005, 1.0), handlelength=1.1, handleheight=1.1,
               handletextpad=0.5, columnspacing=1.6)
    fig.text(0.005, 0.012, "The controller's choice when it holds cash and ETH is where it started, playing for the top "
             f"{GOAL} of {teams}. Made-up fields, everyone starting at $1M.", color=c["muted"], fontsize=9)
    fig.subplots_adjust(left=0.085, right=0.985, top=0.83, bottom=0.14, wspace=0.05)
    fig.savefig(path, transparent=True, dpi=200)
    plt.close(fig)


# Day-end valuations (23:50): hour of the round, our gain %, our rank of 71, third best rival's gain %.
FINAL_DAYS = [(23.83, -6.8, 71, 6.5), (47.83, -5.5, 67, 3.1), (71.83, -8.6, 69, 6.0), (95.83, -0.5, 48, 4.4),
              (119.83, 2.7, 11, 6.7)]
BOUGHT_H, BOUGHT_AT = 8.52, 1478.2                    # Monday 08:31, Coinbase's price in that minute


def draw_final(mode: str, path: str) -> None:
    c = THEMES[mode]
    plt.rcParams.update({"svg.fonttype": "none", "font.family": "sans-serif",
                         "font.sans-serif": FONTS, "font.size": 11})
    here = os.path.dirname(os.path.abspath(__file__))
    hours, eth = np.loadtxt(os.path.join(here, "final_eth.csv"), delimiter=",", skiprows=1, unpack=True)
    ours = np.where(hours < BOUGHT_H, 0.0, (0.999 * 0.999 * eth / BOUGHT_AT - 1.0) * 100)
    fig, ax = plt.subplots(figsize=(10, 4.3))
    fig.patch.set_alpha(0.0)
    ax.set_facecolor("none")
    ax.axhline(0, color=c["muted"], lw=1, ls=(0, (4, 3)), zorder=1)
    ax.plot(hours, ours, color=c["bellman"], lw=2, zorder=2, solid_joinstyle="round")
    for h, gain, rank, third in FINAL_DAYS:
        ax.plot(h, third, "o", ms=9, color=c["chase"], mec=c["surface"], mew=2, zorder=3)
        ax.plot(h, gain, "o", ms=9, color=c["bellman"], mec=c["surface"], mew=2, zorder=4)
        ax.annotate(f"{third:+.1f}%", (h, third), xytext=(0, 10), textcoords="offset points", ha="center",
                    color=c["muted"], fontsize=10)
        label, dx, dy, ha = {71: ("71st, last", -9, -6, "right"), 67: ("67th", 4, 24, "left")}.get(
            rank, (f"{rank}th", 9, -4, "left"))                        # placed clear of the line
        ax.annotate(label, (h, gain), xytext=(dx, dy), textcoords="offset points", ha=ha, va="top",
                    color=c["text"], fontsize=11, fontweight="bold")
    ax.annotate("all in on ETH,\nMonday 08:31", (BOUGHT_H, 0), xytext=(4, 22), textcoords="offset points", ha="left",
                color=c["text"], fontsize=10)
    ax.set_xlim(0, 128)
    ax.set_ylim(-13, 9.5)
    ax.set_xticks([12, 36, 60, 84, 108])
    ax.set_xticklabels(["Mon Dec 14", "Tue", "Wed", "Thu", "Fri"], color=c["muted"], fontsize=9.5)
    ax.set_yticks([-10, -5, 0, 5])
    ax.set_yticklabels(["-10%", "-5%", "$1M", "+5%"], color=c["muted"], fontsize=9.5)
    ax.grid(axis="y", color=c["grid"], lw=1)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)
    for side in ax.spines.values():
        side.set_visible(False)
    handles = [plt.Line2D([], [], marker="o", lw=2, ms=9, color=c["bellman"], mec=c["surface"], mew=2),
               plt.Line2D([], [], marker="o", ls="", ms=9, color=c["chase"], mec=c["surface"], mew=2)]
    fig.legend(handles, ["Our account, with our rank of 71 at the end of each day", "Third best rival: the bar for the podium"],
               loc="upper left", ncol=2, frameon=False, labelcolor=c["text"], bbox_to_anchor=(0.005, 1.0),
               handletextpad=0.5, columnspacing=3)
    fig.text(0.005, 0.012, "Dots: the recorded leaderboard at 23:50 Polish time with open loans subtracted (within about 0.3%). "
             "Line: ETH's price on Coinbase.", color=c["muted"], fontsize=9)
    fig.subplots_adjust(left=0.062, right=0.99, top=0.88, bottom=0.14)
    fig.savefig(path, format="svg", transparent=True, metadata={"Date": None})
    plt.close(fig)


def draw(mode: str, path: str) -> None:
    c = THEMES[mode]
    plt.rcParams.update({"svg.fonttype": "none", "font.family": "sans-serif",
                         "font.sans-serif": FONTS, "font.size": 11})
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.6), sharey=True)
    fig.patch.set_alpha(0.0)
    ys = list(range(len(FIELDS)))[::-1]
    for ax, (title, data) in zip(axes, PANELS):
        ax.set_facecolor("none")
        for y, lo, hi in zip(ys, data["chase"], data["bellman"]):
            ax.plot([lo, hi], [y, y], color=c["link"], lw=2, zorder=1, solid_capstyle="round")
            ax.plot(lo, y, "o", ms=10, color=c["chase"], mec=c["surface"], mew=2, zorder=3)
            ax.plot(hi, y, "o", ms=10, color=c["bellman"], mec=c["surface"], mew=2, zorder=3)
            ax.annotate(f"{lo:.0f}%", (lo, y), xytext=(-9, 0), textcoords="offset points", ha="right",
                        va="center", color=c["muted"], fontsize=10)
            ax.annotate(f"{hi:.0f}%", (hi, y), xytext=(9, 0), textcoords="offset points", ha="left",
                        va="center", color=c["text"], fontsize=10, fontweight="bold")
        ax.set_title(title, loc="left", color=c["text"], fontsize=11.5, pad=10)
        ax.set_xlim(0, 100)
        ax.set_xticks([0, 25, 50, 75, 100])
        ax.set_xticklabels(["0%", "25%", "50%", "75%", "100%"], color=c["muted"], fontsize=9.5)
        ax.set_yticks(ys)
        ax.set_yticklabels(FIELDS, color=c["text"])
        ax.set_ylim(-0.6, len(FIELDS) - 0.4)
        ax.grid(axis="x", color=c["grid"], lw=1)
        ax.set_axisbelow(True)
        ax.tick_params(length=0)
        for side in ax.spines.values():
            side.set_visible(False)
    handles = [plt.Line2D([], [], marker="o", ls="", ms=9, color=c["bellman"], mec=c["surface"], mew=2),
               plt.Line2D([], [], marker="o", ls="", ms=9, color=c["chase"], mec=c["surface"], mew=2)]
    fig.legend(handles, ["Bellman controller", "Best chase-and-lock variant"], loc="upper left", ncol=2,
               frameon=False, labelcolor=c["text"], bbox_to_anchor=(0.005, 1.0), handletextpad=0.3,
               columnspacing=1.6)
    fig.text(0.005, 0.01, "285 historical 5-day rounds per simulated field (2022-2026 prices). "
             "Each percentage is about \u00b13 points (one standard error).", color=c["muted"], fontsize=9)
    fig.subplots_adjust(left=0.1, right=0.97, top=0.8, bottom=0.17, wspace=0.16)
    fig.savefig(path, format="svg", transparent=True, metadata={"Date": None})
    plt.close(fig)


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    for mode in THEMES:
        for name, make in ((f"policy-{mode}.png", draw_policy), (f"final-{mode}.svg", draw_final),
                           (f"backtest-{mode}.svg", draw)):
            make(mode, os.path.join(here, name))
            print(f"wrote docs/img/{name}")
