#!/usr/bin/env python3
"""Figures of the final report (README.md), drawn only from aggregated results committed to this repository.

    python docs/report/make_figures.py          # writes docs/report/figs/*.png

Inputs (no market data):
  research-portal/portal/data/liquidity_clocks.json  Jeff Li's 5-minute buckets, aggregated by time of day (Part I)
  research-portal/portal/data/yicheng_study.json     written by research/ladders/paper/build/make_portal.py (Part II)
  research-portal/portal/data/futures.json           China-CME futures comparison of the research portal (Part III)

Style: white surface, two categorical slots (blue #257de0, orange #f47230), text in ink colours, hairline solid grid,
direct labels instead of colour-only identity. Every figure is deterministic: same inputs, same PNG.
"""
from __future__ import annotations

import json
import math
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(ROOT, "research-portal", "portal", "data")
OUT = os.path.join(ROOT, "docs", "report", "figs")

SURFACE = "#ffffff"
INK = "#191919"
INK2 = "#666666"
GRID = "#e6e6e6"
BAND = "#f3f3f3"
BLUE = "#257de0"    # categorical slot 1
ORANGE = "#f47230"  # categorical slot 2

plt.rcParams.update({
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "font.family": "DejaVu Sans", "font.size": 9, "text.color": INK,
    "axes.edgecolor": GRID, "axes.labelcolor": INK2, "axes.titlecolor": INK,
    "axes.titlesize": 10, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "xtick.color": INK2, "ytick.color": INK2, "xtick.labelsize": 8, "ytick.labelsize": 8,
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "grid.linestyle": "-",
    "svg.hashsalt": "group4", "pdf.fonttype": 42,
})


def load(name: str):
    with open(os.path.join(DATA, name), encoding="utf-8") as fh:
        return json.load(fh)


def save(fig, name: str) -> None:
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    fig.savefig(path, dpi=200, bbox_inches="tight", metadata={"Software": None})
    plt.close(fig)
    print("wrote", os.path.relpath(path, ROOT))


# ---------------------------------------------------------------- Part I: the 24-hour liquidity clock
SESSION_LABEL = {"asia": "Asia", "europe": "Europe", "us": "US cash", "off": ""}


def session_runs(labels):
    """Consecutive runs of equal session labels: (label, first_bin, last_bin)."""
    runs, start = [], 0
    for i in range(1, len(labels) + 1):
        if i == len(labels) or labels[i] != labels[start]:
            runs.append((labels[start], start, i - 1))
            start = i
    return runs


def clock_figure() -> None:
    lc = load("liquidity_clocks.json")
    series = [("ES_front", "E-mini S&P 500 (ES, front month)", BLUE),
              ("BTC_Feb", "CME Bitcoin (SecurityID 42078358, Feb 2025)", ORANGE)]
    metrics = [("depth5_bid", "Depth at the 5 best bids (contracts)"),
               ("spread_ticks", "Quoted spread (ticks)")]
    fig, axes = plt.subplots(2, 2, figsize=(10.5, 5.6), sharex=True)
    for r, (key, title, colour) in enumerate(series):
        c = lc["clocks"][key]
        hours = c["hour_ct"]
        mask = [h > 0.1 for h in c["halt_share"]]  # the 16:00-17:00 CT maintenance halt
        for col, (m, mtitle) in enumerate(metrics):
            ax = axes[r][col]
            y = [None if (bad or v is None) else v for v, bad in zip(c[m]["mean"], mask)]
            ys = [v for v in y if v is not None]
            lo, hi = 0.0, max(ys) * 1.18
            # the London/New York overlap is part of the New York cash session (08:30-15:00 CT)
            labels = ["us" if lab == "europe+us" else lab for lab in c["session"]]
            for lab, a, b in session_runs(labels):
                if lab in ("asia", "us"):
                    ax.axvspan(hours[a], hours[b] + 5 / 60, color=BAND, zorder=0, linewidth=0)
                if lab != "off" and r == 0 and (hours[b] - hours[a]) >= 2:
                    ax.text((hours[a] + hours[b]) / 2, 1.02, SESSION_LABEL[lab], transform=ax.get_xaxis_transform(),
                            ha="center", va="bottom", fontsize=7.5, color=INK2)
            ax.plot(hours, [math.nan if v is None else v for v in y], color=colour, linewidth=2, solid_capstyle="round")
            ax.set_ylim(lo, hi)
            ax.set_xlim(0, 24)
            ax.set_xticks(range(0, 25, 3))
            ax.set_xticklabels([f"{h:02d}:00" for h in range(0, 25, 3)])
            ax.grid(axis="x", visible=False)
            if r == 0:
                ax.set_title(mtitle, pad=16)
            if col == 0:
                ax.set_ylabel(title.split(" (")[0], color=INK, fontsize=8.5)
            # label the peak only
            k = max(range(len(y)), key=lambda i: -1 if y[i] is None else y[i])
            fmt = "{:.0f}" if m == "depth5_bid" else "{:.2f}"
            ax.annotate(fmt.format(y[k]), (hours[k], y[k]), xytext=(4, 2), textcoords="offset points",
                        fontsize=7.5, color=INK)
    fig.supxlabel("Chicago time (CT). Grey bands: Tokyo cash session and New York cash session (08:30–15:00 CT)",
                  fontsize=8, color=INK2, y=0.035)
    legend = [Line2D([0], [0], color=BLUE, lw=2, label=series[0][1]),
              Line2D([0], [0], color=ORANGE, lw=2, label=series[1][1])]
    fig.legend(handles=legend, loc="lower center", ncol=2, frameon=False, bbox_to_anchor=(0.5, -0.03), fontsize=8)
    fig.suptitle("Liquidity clock: mean of trusted 5-minute buckets by time of day "
                 "(ES Feb 3 – Apr 30, BTC Feb 3 – Feb 28, 2025; halt bins masked)",
                 x=0.01, ha="left", fontsize=9, color=INK2, y=1.02)
    fig.tight_layout()
    save(fig, "clock_24h.png")


# ---------------------------------------------------------------- Part II: who leads on each ladder
def ladder_figure() -> None:
    ys = load("yicheng_study.json")
    mid = {d["pair"]: d["value"] for d in ys["rankings"]["midquote"]["whole"]}
    mic = {d["pair"]: d["value"] for d in ys["rankings"]["microprice"]["whole"]}
    tick = {p["pair"]: p["tick_ratio"] for p in ys["pairs"]}
    pairs = sorted(mid, key=lambda p: (tick[p] > 1, -mic[p]))  # same-tick ladders first, then coarse-tick
    fig, ax = plt.subplots(figsize=(8.6, 7.2))
    ypos = []
    y = 0.0
    prev_coarse = False
    for p in pairs:
        coarse = tick[p] > 1
        if coarse and not prev_coarse:
            y += 0.9  # gap between the two groups
        ypos.append(y)
        prev_coarse = coarse
        y += 1
    ypos = [max(ypos) - v for v in ypos]
    for p, yy in zip(pairs, ypos):
        a, b = mid[p], mic[p]
        ax.plot([a, b], [yy, yy], color=GRID, linewidth=3, solid_capstyle="round", zorder=1)
        ax.scatter([b], [yy], s=52, color=ORANGE, zorder=3, edgecolors=SURFACE, linewidths=1.5)
        ax.scatter([a], [yy], s=30, color=BLUE, zorder=4, edgecolors=SURFACE, linewidths=1.0)
    ax.axvline(0.5, color=INK2, linewidth=0.8, zorder=2)
    ax.text(0.505, max(ypos) + 0.9, "even split (0.5)", fontsize=7.5, color=INK2, va="bottom")
    labels = [f"{p}" + (f"   (tick {tick[p]:g}×)" if tick[p] > 1 else "") for p in pairs]
    ax.set_yticks(ypos)
    ax.set_yticklabels(labels, fontsize=8, color=INK)
    ax.tick_params(axis="y", length=0)
    ax.grid(axis="y", visible=False)
    ax.set_xlim(0, 0.8)
    ax.set_ylim(min(ypos) - 0.8, max(ypos) + 1.6)
    ax.set_xlabel("Information share of the smaller contract (1 ms VECM, midpoint of Hasbrouck bounds, 60 days)")
    same_top = ypos[0]
    coarse_top = ypos[[tick[p] > 1 for p in pairs].index(True)]
    ax.text(0.005, same_top + 0.75, "Same tick as the large contract", ha="left", fontsize=8, color=INK,
            fontweight="bold")
    ax.text(0.005, coarse_top + 0.75, "Coarser tick (2–5×): the midquote understates the small contract", ha="left",
            fontsize=8, color=INK, fontweight="bold")
    # direct labels on the top row so identity is not colour-only
    p0, y0 = pairs[0], ypos[0]
    ax.annotate("midquote", (mid[p0], y0), xytext=(0, 7), textcoords="offset points", ha="center", fontsize=7.5,
                color=INK)
    ax.annotate("microprice", (mic[p0], y0), xytext=(0, 7), textcoords="offset points", ha="center", fontsize=7.5,
                color=INK)
    legend = [Line2D([0], [0], marker="o", color="none", markerfacecolor=BLUE, markeredgecolor=SURFACE,
                     markersize=7, label="midquote"),
              Line2D([0], [0], marker="o", color="none", markerfacecolor=ORANGE, markeredgecolor=SURFACE,
                     markersize=8, label="size-weighted microprice")]
    ax.legend(handles=legend, loc="lower right", frameon=False, fontsize=8)
    ax.set_title("Who discovers prices on CME's contract-size ladders (21 pairs, Feb 3 – Apr 30, 2025)")
    fig.tight_layout()
    save(fig, "ladder_dumbbell.png")


# ---------------------------------------------------------------- Part III: overnight transmission China <-> US
def leadlag_figure() -> None:
    fu = load("futures.json")
    names = {"gold": "Gold", "silver": "Silver", "copper": "Copper", "crude": "Crude oil",
             "soybeans": "Soybeans", "soymeal": "Soymeal"}
    order = [c for c in ["gold", "silver", "crude", "soymeal", "soybeans", "copper"] if c in fu]
    fig, ax = plt.subplots(figsize=(8.6, 4.2))
    h = 0.34
    for i, c in enumerate(order):
        ll = fu[c]["cross_market"]["lead_lag"]
        y = len(order) - 1 - i
        for dy, key, colour in ((h / 2 + 0.02, "us_to_china", BLUE), (-h / 2 - 0.02, "china_to_us", ORANGE)):
            r = ll[key]["corr"]
            t = ll[key]["t_stat"]
            ax.barh(y + dy, r, height=h, color=colour, zorder=2)
            ax.text(r + (0.012 if r >= 0 else -0.012), y + dy, f"{r:+.2f}  (t {t:+.1f})",
                    ha="left" if r >= 0 else "right", va="center", fontsize=7.5, color=INK)
    ax.axvline(0, color=INK2, linewidth=0.8, zorder=3)
    ax.set_yticks(range(len(order)))
    ax.set_yticklabels([names[c] for c in reversed(order)], fontsize=8.5, color=INK)
    ax.tick_params(axis="y", length=0)
    ax.grid(axis="y", visible=False)
    ax.set_xlim(-0.45, 0.8)
    ax.set_xlabel("Correlation across 50 matched dates (t-statistic of the slope in brackets)")
    legend = [plt.Rectangle((0, 0), 1, 1, color=BLUE, label="US close-to-close return → next China opening gap"),
              plt.Rectangle((0, 0), 1, 1, color=ORANGE, label="China close-to-close return → next CME opening gap")]
    ax.legend(handles=legend, loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=2, frameon=False, fontsize=7.5)
    ax.set_title("Overnight transmission between CME Group and China futures (Feb – Apr 2025)")
    fig.tight_layout()
    save(fig, "china_us_leadlag.png")


if __name__ == "__main__":
    clock_figure()
    ladder_figure()
    leadlag_figure()
