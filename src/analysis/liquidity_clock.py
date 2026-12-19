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
from zoneinfo import ZoneInfo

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


def _trusted(df: pd.DataFrame, min_coverage: float = 0.5) -> pd.Series:
    """Buckets whose book was trusted for at least half of their time: the only ones a session statistic counts.

    `bucket_metrics` blanks the book metrics in the other buckets, but volume is a plain sum and stays 0 there
    (a shut market, a day without captures). Averaged over every bucket, the US-hours volume of the February 2025
    Bitcoin sample is 51 contracts per 5 minutes; over the trusted ones it is 59 (found 2026-12-19).
    """
    if "coverage" not in df:
        return pd.Series(True, index=df.index)
    return df["coverage"] >= min_coverage


def us_cash_hours(df: pd.DataFrame) -> pd.Series:
    """Inside New York 09:30-16:00: the table's `in_us_cash` column, or the bucket start in New York time."""
    if "in_us_cash" in df:
        return df["in_us_cash"].astype(bool)
    ny = pd.to_datetime(df["bucket_start_utc"], utc=True).dt.tz_convert(ZoneInfo("America/New_York"))
    s = ny.dt.hour * 3600 + ny.dt.minute * 60 + ny.dt.second
    return (s >= 9 * 3600 + 30 * 60) & (s < 16 * 3600)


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

    Only buckets whose book was trusted for at least half of the time enter the median (`_trusted`): for the book
    metrics that makes no difference, metrics.py already blanks them elsewhere, but volume is a plain sum, and a
    Sunday afternoon on which the market is shut must not count as a day that traded 0. The share of trusted
    buckets per time of day is drawn as a thin line when show_cov. The sample dates on the x axis are read from
    the trusted buckets.
    """
    if metric not in METRICS:
        raise ValueError(f"metric must be one of {sorted(METRICS)}")
    label, logy = METRICS[metric]
    d = df.dropna(subset=["bucket_start_utc"]).copy()
    d["ct_min"] = _minute_of_day(d)
    d["trusted"] = _trusted(d)
    syms = list(symbols) if symbols else sorted(d["symbol"].unique())
    fig, axes = plt.subplots(len(syms), 1, figsize=(11, 3.2 * len(syms)), squeeze=False, sharex=True)
    for ax, sym in zip(axes[:, 0], syms):
        g = d[d["symbol"] == sym]
        prof = g[g["trusted"]].groupby("ct_min")[metric].median()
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
    on = pd.to_datetime(d.loc[d["trusted"], "bucket_start_utc"], utc=True)
    span = f"sample {on.min():%Y-%m-%d} to {on.max():%Y-%m-%d}" if len(on) else "no bucket with a trusted book"
    axes[-1, 0].set_xlabel(f"Chicago local time (Globex clock); {span}, 5-minute buckets")
    fig.suptitle("Liquidity clock — median per time of day over the sample", y=0.995, fontsize=12)
    fig.tight_layout()
    if save:
        fig.savefig(save, dpi=160, bbox_inches="tight")
    return fig


def session_means(df: pd.DataFrame, metric: str, by_day: bool = False, min_coverage: float = 0.5) -> pd.DataFrame:
    """Mean/median of `metric` per symbol and session label, over the trusted buckets (see `_trusted`)."""
    d = df.dropna(subset=["bucket_start_utc", metric])
    d = d[_trusted(d, min_coverage)]
    d = d[d["session_name"] != "off"]
    keys = ["symbol", "session_name"] + (["trading_day"] if by_day and "trading_day" in d else [])
    return d.groupby(keys)[metric].agg(["count", "mean", "median", "std"]).reset_index()


TABLE_METRICS = ("volume", "spread_bp", "spread_ticks", "depth1_bid", "depth5_bid", "rv_bp")


def session_table(df: pd.DataFrame, metrics: Sequence[str] = TABLE_METRICS, min_coverage: float = 0.5) -> pd.DataFrame:
    """The three cash sessions side by side, per symbol: count, mean and median of every metric (long format).

    Asia and Europe are the `asia` and `europe` labels of `sessions.py`: Tokyo 09:00-15:00, and London from 08:00
    local until New York opens. US is the whole New York session, 09:30-16:00 (`us_cash_hours`), not the label
    `us`, which is the afternoon only - the morning is labelled `europe+us`. On the February 2025 Bitcoin sample
    the label gives 56 contracts for the trusted buckets of the afternoon, 48 when the shut Sunday afternoons are
    counted too; the session trades 59 (found 2026-12-19).
    """
    d = df[_trusted(df, min_coverage)]
    us = us_cash_hours(d)
    out = []
    for sym, g in d.groupby("symbol"):
        for name, m in (("asia", g["session_name"] == "asia"), ("europe", g["session_name"] == "europe"), ("us", us[g.index])):
            for metric in metrics:
                if metric in g:
                    v = g.loc[m, metric].dropna()
                    out.append(dict(symbol=sym, session=name, metric=metric, count=len(v),
                                    mean=v.mean() if len(v) else np.nan, median=v.median() if len(v) else np.nan))
    return pd.DataFrame(out, columns=["symbol", "session", "metric", "count", "mean", "median"])
