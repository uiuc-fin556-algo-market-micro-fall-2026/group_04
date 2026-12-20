#!/usr/bin/env python3
"""Figures of the paper (PDF, vector) from the same result files as the tables. Run from paper/:
    python3 build/make_figures.py
Colour roles, fixed across figures: midquote = blue (#257de0), microprice = orange (#f47230); benchmarks and
model references in grey. Palette validated with the dataviz validator (light surface, all pairs).
"""
import math
import os
import statistics
import sys
from collections import defaultdict
from datetime import date

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources as S  # noqa: E402

OUT = os.path.join(S.PAPER, "figures")
MID, MIC = "#257de0", "#f47230"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({
    "font.family": "serif", "font.serif": ["Times New Roman", "Times", "DejaVu Serif"], "mathtext.fontset": "stix",
    "font.size": 8.5, "axes.titlesize": 9, "axes.labelsize": 8.5, "xtick.labelsize": 8, "ytick.labelsize": 8,
    "legend.fontsize": 7.5, "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2,
    "ytick.color": INK2, "text.color": INK, "axes.linewidth": 0.6, "xtick.major.width": 0.6,
    "ytick.major.width": 0.6, "axes.spines.top": False, "axes.spines.right": False, "pdf.fonttype": 42,
    "savefig.bbox": "tight", "savefig.pad_inches": 0.02})


def grid(ax, axis="y"):
    ax.grid(axis=axis, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)


def save(fig, name):
    fig.savefig(os.path.join(OUT, name + ".pdf"), metadata={"CreationDate": None})  # byte-stable rebuilds
    fig.savefig(os.path.join(OUT, name + ".png"), dpi=200)
    plt.close(fig)


md7 = S.stage7()
desc = {r["ladder"]: r for r in S.section(md7, "1. Description")[0]}
v7 = defaultdict(dict)
for r in S.section(md7, "2. Price discovery")[0]:
    v7[r["ladder"]][r["grid"]] = r
for r in S.section(md7, "9. Robustness")[0]:
    v7[r["ladder"]][r["grid"]] = r


def notional_share(lad):
    d = desc[lad]
    b, s, q = S.num(d["vol B/day"]), S.num(d["vol S/day"]), S.num(d["ratio"])
    return (s / q) / (b + s / q)


# ---------------------------------------------------------------- Figure 1: IS vs notional share
OFF = {  # per panel: ladder -> (dx, dy, ha) in points
    "1 ms": {"NQ-MNQ": (-4, 7, "right"), "BTC-MBT": (6, 0, "left"), "ES-MES": (8, 0, "left"),
             "GC-MGC": (0, -9, "center"), "NG-MNG": (-6, 0, "right"), "GC-QO": (6, 4, "left"),
             "NG-QG": (6, -4, "left"), "HG-QC": (6, -3, "left"), "6J-MJY": (0, 8, "center"),
             "GC-1OZ": (0, -8, "center")},
    "1 ms micro": {"NQ-MNQ": (0, 8, "center"), "BTC-MBT": (6, -6, "left"),
                   "GC-MGC": (-6, 4, "right"), "NG-QG": (-6, 4, "right"), "GC-QO": (6, 3, "left"),
                   "NG-MNG": (6, -4, "left"), "CL-QM": (6, -3, "left"), "HG-QC": (6, -3, "left"),
                   "6J-MJY": (0, 8, "center"), "GC-1OZ": (6, -5, "left")}}
fig, axes = plt.subplots(1, 2, figsize=(6.6, 2.9), sharey=True)
for ax, (key, col, title) in zip(axes, (("1 ms", MID, "Midquote"), ("1 ms micro", MIC, "Microprice"))):
    for lads, mk, face in ((S.SAME_TICK, "o", col), (S.COARSE_TICK, "^", "white")):
        x = [notional_share(l) for l in lads]
        y = [S.num(v7[l][key]["IS(S) mid mean"]) for l in lads]
        ax.scatter(x, y, s=22, marker=mk, facecolor=face, edgecolor=col, linewidth=1.0, zorder=3)
    for lad in S.LADDERS:
        if lad in OFF[key]:
            dx, dy, ha = OFF[key][lad]
            ax.annotate(lad.replace("-", "–"), (notional_share(lad), S.num(v7[lad][key]["IS(S) mid mean"])),
                        xytext=(dx, dy), textcoords="offset points", fontsize=6, color=INK2, ha=ha, va="center")
    ax.set_xscale("log")
    ax.set_xlim(1e-4, 0.6)
    ax.set_ylim(0, 0.75)
    ax.axhline(0.5, color=INK2, linewidth=0.6, linestyle=(0, (3, 3)), zorder=1)
    ax.set_title(title, loc="left", color=INK)
    ax.set_xlabel("Notional share of S (log scale)")
    grid(ax, "both")
axes[0].set_ylabel("Information share of S, 1 ms")
handles = [Line2D([], [], marker="o", linestyle="", markerfacecolor=INK2, markeredgecolor=INK2, markersize=5,
                  label="S has the same tick as B"),
           Line2D([], [], marker="^", linestyle="", markerfacecolor="white", markeredgecolor=INK2, markersize=5,
                  label="S has a coarser tick")]
fig.tight_layout(w_pad=1.0, rect=(0, 0, 1, 0.93))
fig.legend(handles=handles, loc="upper center", ncol=2, frameon=False, bbox_to_anchor=(0.5, 1.0))
save(fig, "f1_share")

# ---------------------------------------------------------------- Figure 3: simulation
sim = S.read_tsv(os.path.join(S.SIM, "main_sj0.6.tsv"))
cell = defaultdict(list)
for r in sim:
    cell[(r["rS"], float(r["kS"]), r["price"])].append(float(r["isS"]))
K = [1.0, 2.0, 2.5, 4.0, 5.0]
fig, axes = plt.subplots(1, 2, figsize=(6.6, 2.7), sharey=True)
for ax, (rS, title) in zip(axes, (("0.2", "Equal information"), ("0.1", "S refreshes half as often as B"))):
    def ys(p):
        return [statistics.fmean(cell[(rS, k, p)]) for k in K]
    ax.plot(K, ys("f"), color=INK2, linewidth=1.2, linestyle=(0, (4, 2)), zorder=2)
    ax.plot(K, ys("mid"), color=MID, linewidth=2, marker="o", markersize=4, zorder=4)
    for p, ls in (("mic0.05", "-"), ("mic0.1", (0, (5, 2))), ("mic0.2", (0, (1.5, 1.5)))):
        ax.plot(K, ys(p), color=MIC, linewidth=1.5, linestyle=ls, zorder=3)
    lab = [("f", "fair value", INK2), ("mid", "midquote", MID), ("mic0.05", r"micro $\eta$=0.05", MIC),
           ("mic0.1", r"micro $\eta$=0.1", MIC), ("mic0.2", r"micro $\eta$=0.2", MIC)]
    pos = sorted(((ys(p)[-1], txt) for p, txt, c in lab))
    ly = [y for y, _ in pos]
    for i in range(1, len(ly)):  # push labels apart (min gap 0.028)
        ly[i] = max(ly[i], ly[i - 1] + 0.028)
    for (y0, txt), y1 in zip(pos, ly):
        ax.annotate(txt, (5.0, y0), xytext=(5.25, y1), textcoords="data", fontsize=6.3, color=INK2, va="center")
    ax.set_title(title, loc="left")
    ax.set_xlabel("Tick of S in ticks of B ($k$)")
    ax.set_xticks(K)
    ax.set_xticklabels(["1", "2", "2.5", "4", "5"])
    ax.set_xlim(0.8, 6.6)
    ax.set_ylim(0, 0.56)
    grid(ax)
# the labels at k = 5 are close in the right panel: nudge by re-annotating is avoided; check the PNG
axes[0].set_ylabel("Simulated information share of S")
fig.tight_layout(w_pad=1.0)
save(fig, "f3_sim")

# ---------------------------------------------------------------- Figures needing stage 8
PS = os.path.join(S.RESULTS, "paper_stats.md")
if os.path.exists(PS):
    rows = []
    sec = False
    head = None
    for line in open(PS, encoding="utf-8"):
        if line.startswith("## "):
            sec = line.startswith("## 2.")
            head = None
            continue
        if sec and line.startswith("|"):
            c = [x.strip() for x in line.strip().strip("|").split("|")]
            if head is None:
                head = c
            elif not set("".join(c)) <= set("-: "):
                rows.append(dict(zip(head, c)))
    P = {(r["variant"], r["price"], r["grid"], r["finer − coarser"]): r for r in rows}
    simgap = {}
    for k in (2.5, 4.0, 5.0):
        simgap[k] = statistics.fmean(cell[("0.2", 1.0, "mid")]) - statistics.fmean(cell[("0.2", k, "mid")])
    fig, ax = plt.subplots(figsize=(6.6, 2.9))
    names = []
    for i, (und, fine, coarse) in enumerate(S.PAIRS):
        y = len(S.PAIRS) - 1 - i
        k = S.num(desc[f"{und}-{coarse}"]["tick S/B"])
        names.append((y, f"{und}: {fine} − {coarse}  ($k$={k:g})"))
        for price, col, dy in (("mid", MID, 0.13), ("microprice", MIC, -0.13)):
            r = P.get(("all", price, "1 ms", f"{fine} − {coarse}"))
            if not r:
                continue
            m = S.num(r["mean"].replace("−", "-"))
            lo, hi = S.interval(r["95% block-bootstrap"])
            ax.plot([lo, hi], [y + dy, y + dy], color=col, linewidth=1.6, solid_capstyle="round", zorder=3)
            ax.plot([m], [y + dy], marker="o", color=col, markersize=5, zorder=4, markeredgecolor="white",
                    markeredgewidth=0.8)
        ax.plot([simgap[k]], [y + 0.13], marker="D", markersize=5, markerfacecolor="white", markeredgecolor=INK2,
                markeredgewidth=1.0, zorder=2)
    ax.axvline(0, color=INK2, linewidth=0.7)
    ax.set_yticks([y for y, _ in names])
    ax.set_yticklabels([n for _, n in names])
    ax.set_xlabel("Information share of finer-tick S minus coarser-tick S (1 ms, mean over days, 95% CI)")
    ax.set_ylim(-0.6, len(S.PAIRS) - 0.4)
    grid(ax, "x")
    handles = [Line2D([], [], color=MID, marker="o", linewidth=1.6, markersize=5, label="Midquote"),
               Line2D([], [], color=MIC, marker="o", linewidth=1.6, markersize=5, label="Microprice"),
               Line2D([], [], color=INK2, marker="D", linestyle="", markerfacecolor="white", markersize=5,
                      label="Model, equal information, midquote")]
    ax.legend(handles=handles, loc="upper left", frameon=False)
    fig.tight_layout()
    save(fig, "f2_paired")

SER = os.path.join(S.RESULTS, "series.tsv")
if os.path.exists(SER):
    ser = defaultdict(dict)
    for r in S.read_tsv(SER):
        if r["variant"] == "all" and r["grid"] == "1":
            ser[(r["ladder"], r["kind"])][r["sd"]] = float(r["isS"])
    fig, axes = plt.subplots(2, 1, figsize=(6.6, 3.6), sharex=True)
    for ax, lad in zip(axes, ("BTC-MBT", "NQ-MNQ")):
        for kind, col, name in (("V", MID, "Midquote"), ("U", MIC, "Microprice")):
            d = ser.get((lad, kind), {})
            xs = sorted(d)
            ax.plot([date.fromisoformat(x) for x in xs], [d[x] for x in xs], color=col, linewidth=1.4, label=name,
                    marker="o", markersize=2.2)
        ax.set_ylim(0, 1)
        ax.axhline(0.5, color=INK2, linewidth=0.6, linestyle=(0, (3, 3)))
        ax.set_title(lad.replace("-", "–"), loc="left")
        if lad == "BTC-MBT":
            # expiry of the February Bitcoin contract (not in the instrument list): before it the ladder uses the March contract
            ax.axvline(date(2025, 2, 28), color=INK2, linewidth=0.8, linestyle=(0, (1, 2)))
            ax.text(date(2025, 2, 28), 0.04, " Feb. contract expires", color=INK2, fontsize=7, ha="left", va="bottom")
        ax.set_ylabel("IS of S, 1 ms")
        grid(ax)
    axes[0].legend(loc="lower right", frameon=False, ncol=2)
    fig.autofmt_xdate(rotation=0, ha="center")
    fig.tight_layout(h_pad=0.6)
    save(fig, "f4_series")
print("make_figures: " + ", ".join(sorted(x for x in os.listdir(OUT) if x.endswith(".pdf"))))
