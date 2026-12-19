"""Liquidity-clock figures: a metric over the 24-hour day, averaged across the sample, with sessions shaded.

The x axis is Chicago local time (Globex's own clock): the US cash session (09:30–16:00 New York, which is
08:30–15:00 in Chicago) and the 17:00 CT reopen that starts the next trading day sit at fixed positions in CT. London and Tokyo hours are shown as
approximate bands (their offset vs Chicago shifts by one hour during the three weeks between the US and UK
DST switches in March — the `session_name` column in the Parquet is the exact source, the bands are a visual aid).

Usage:
    from src.analysis.liquidity_clock import liquidity_clock
    liquidity_clock(df, "spread_bp")                  # one figure, one panel per symbol
    liquidity_clock(df, "spread_bp", save="docs/report/figs/spread_clock.png")
"""
from __future__ import annotations

from typing import Optional, Sequence

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

CHICAGO = "America/Chicago"
METRICS = {
    "spread_bp": ("Effective spread (bp of mid)", True),        # (label, log scale?)
    "spread_ticks": ("Effective spread (ticks)", True),
    "depth1_bid": ("Depth at best bid (contracts)", True),
    "depth5_bid": ("Depth, 5 levels, bid side (contracts)", True),
    "depth5_ask": ("Depth, 5 levels, ask side (contracts)", True),
    "imbalance5": ("Order-book imbalance, 5 levels (bid-ask)/(bid+ask)", False),
    "rv_bp": ("Realised volatility of mid (bp per 5 min)", True),
    "volume": ("Traded volume (contracts per 5 min)", True),
}


def _minute_of_day(df: pd.DataFrame) -> np.ndarray:
    ct = pd.to_datetime(df["bucket_start_utc"], utc=True).dt.tz_convert(CHICAGO)
    return (ct.dt.hour * 60 + ct.dt.minute).to_numpy()


def _shade_sessions(ax, sample_df: Optional[pd.DataFrame] = None):
    ax.axvspan(8 * 60 + 30, 15 * 60, color="#4C72B0", alpha=0.10, lw=0)   # US cash 09:30-16:00 New York = 08:30-15:00 Chicago
    ax.axvspan(17 * 60, 24 * 60, color="#4C72B0", alpha=0.06, lw=0)
    ax.text(11 * 60 + 45, 0.97, "US cash 09:30–16:00 ET", transform=ax.get_xaxis_transform(), ha="center", va="top", fontsize=8, color="#4C72B0")
    ax.text(17 * 60 + 30, 0.97, "Globex reopen 17:00 CT", transform=ax.get_xaxis_transform(), ha="left", va="top", fontsize=8, color="#4C72B0")
    ax.axvspan(16 * 60, 17 * 60, color="#999999", alpha=0.25, lw=0)   # maintenance halt, Mon-Thu
    ax.text(16 * 60 + 30, 0.03, "halt", transform=ax.get_xaxis_transform(), ha="center", va="bottom", fontsize=7, color="#555555")
    # approximate London / Tokyo cash hours in CT for a winter day (exact per-day labels live in `session_name`)
    ax.axvline(2 * 60, color="#DD8452", ls=":", lw=1)   # ~08:00 London
    ax.axvline(10 * 60 + 30, color="#DD8452", ls=":", lw=1)  # ~16:30 London
    ax.axvline(17 * 60, color="#55A868", ls=":", lw=1)   # ~09:00 Tokyo
    ax.text(6 * 60 + 15, 0.97, "≈ London cash", transform=ax.get_xaxis_transform(), ha="center", va="top", fontsize=8, color="#DD8452")
    ax.text(21 * 60, 0.90, "≈ Tokyo cash", transform=ax.get_xaxis_transform(), ha="center", va="top", fontsize=8, color="#55A868")


def liquidity_clock(df: pd.DataFrame, metric: str, symbols: Optional[Sequence[str]] = None, smooth: int = 3,
                    save: Optional[str] = None, show_cov: bool = True):
    """One panel per symbol: median `metric` per 5-minute bucket of the Chicago day across all days in `df`.

    Buckets with coverage < 0.5 already carry NaN metrics (metrics.py hides them), so the mean is over
    trustworthy buckets only; the share of such buckets per time of day is drawn as a thin line when show_cov.
    """
    if metric not in METRICS:
        raise ValueError(f"metric must be one of {sorted(METRICS)}")
    label, logy = METRICS[metric]
    d = df.dropna(subset=["bucket_start_utc"]).copy()
    d["ct_min"] = _minute_of_day(d)
    syms = list(symbols) if symbols else sorted(d["symbol"].unique())
    fig, axes = plt.subplots(len(syms), 1, figsize=(11, 3.2 * len(syms)), squeeze=False, sharex=True)
    for ax, sym in zip(axes[:, 0], syms):
        g = d[d["symbol"] == sym]
        prof = g.groupby("ct_min")[metric].median()
        if smooth > 1:
            prof = prof.rolling(smooth, center=True, min_periods=1).median()
        _shade_sessions(ax, g)
        ax.plot(prof.index, prof.values, color="#1F4E79", lw=1.6, label=f"{sym}: median {metric}")
        if show_cov:
            cov = g.groupby("ct_min")["coverage"].mean()
            ax2 = ax.twinx()
            ax2.plot(cov.index, cov.values, color="#C44E52", lw=0.8, alpha=0.7, label="mean coverage (right)")
            ax2.set_ylim(0, 1.05)
            ax2.set_ylabel("coverage", color="#C44E52", fontsize=8)
            ax2.tick_params(axis="y", colors="#C44E52", labelsize=8)
        if logy:
            ax.set_yscale("log")
        ax.set_ylabel(label, fontsize=9)
        ax.set_title(sym, loc="left", fontsize=10)
        ax.grid(axis="y", alpha=0.25)
        h1, l1 = ax.get_legend_handles_labels()
        if show_cov:
            h2, l2 = ax2.get_legend_handles_labels()
            ax.legend(h1 + h2, l1 + l2, fontsize=8, loc="upper left", bbox_to_anchor=(0.0, 0.90))
        else:
            ax.legend(fontsize=8, loc="upper left")
    # the x axis is minutes of the Chicago day - the unit _shade_sessions draws in
    axes[-1, 0].set_xticks(range(0, 24 * 60 + 1, 2 * 60))
    axes[-1, 0].set_xticklabels([f"{h:02d}:00" for h in range(0, 25, 2)])
    axes[-1, 0].set_xlabel("Chicago local time (Globex clock); sample Feb–Apr 2025, 5-minute buckets")
    fig.suptitle("Liquidity clock — median per time of day over the sample", y=0.995, fontsize=12)
    fig.tight_layout()
    if save:
        fig.savefig(save, dpi=160, bbox_inches="tight")
    return fig


def session_means(df: pd.DataFrame, metric: str, by_day: bool = False) -> pd.DataFrame:
    """Mean/median of `metric` per symbol and session (the first table the report needs)."""
    d = df.dropna(subset=["bucket_start_utc", metric])
    d = d[d["session_name"] != "off"]
    keys = ["symbol", "session_name"] + (["trading_day"] if by_day and "trading_day" in d else [])
    return d.groupby(keys)[metric].agg(["count", "mean", "median", "std"]).reset_index()
