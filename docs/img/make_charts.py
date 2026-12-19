"""Draw the README's backtest chart (light and dark versions) from the league results.

Numbers: docs/RESEARCH.md section 11 (285 historical 5-day rounds per simulated field, ties counted
against us, every short paying its nightly roll). "Best chase-and-lock" is the best of the chase
variants in each field. Run from the repo root (needs matplotlib, not a bot dependency):

    pip install matplotlib
    python docs/img/make_charts.py
"""
from __future__ import annotations

import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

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


def draw(mode: str, path: str) -> None:
    c = THEMES[mode]
    plt.rcParams.update({"svg.fonttype": "none", "font.family": "sans-serif",
                         "font.sans-serif": ["Segoe UI", "Helvetica", "Arial", "DejaVu Sans"], "font.size": 11})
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
    fig.savefig(path, format="svg", transparent=True)
    plt.close(fig)


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    for mode in THEMES:
        draw(mode, os.path.join(here, f"backtest-{mode}.svg"))
        print(f"wrote docs/img/backtest-{mode}.svg")
