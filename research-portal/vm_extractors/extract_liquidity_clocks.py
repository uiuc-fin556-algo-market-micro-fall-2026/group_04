#!/usr/bin/env python3
"""Aggregate Jiafeng (Jeff) Li's 5-minute liquidity-clock buckets into one small portal JSON.

Run on the UIUC lab VM only. The inputs are Jeff's bucket Parquet/CSV files under
/student_work/jiafeng4/buckets/ (derived from the CME MDP 3.0 captures in /db_pcaps/).
Only the aggregated output ``liquidity_clocks.json`` (a few hundred KB of per-time-of-day
statistics) may leave the VM; the Parquet/CSV inputs never do.

    nice -n 10 python vm_extractors/extract_liquidity_clocks.py \
        --buckets /student_work/jiafeng4/buckets \
        --out /student_work/ziw5/liqclock/liquidity_clocks.json

Conventions follow Jeff's ``src/analysis/liquidity_clock.py`` (branch fix/liquidity-clock-x-units):
  * the clock bin is the Chicago local time of ``bucket_start_utc`` (America/Chicago, DST-aware,
    so the 2025-03-09 US spring-forward is handled), 5-minute bins 00:00..23:55 (288 bins);
  * session labels are the exact per-bucket ``session_name`` column (Tokyo 09:00-15:00,
    London 08:00-16:30, New York 09:30-16:00 local cash hours; "off" otherwise);
  * only buckets with a trusted book (coverage >= 0.5, Jeff's D21 fix of 2026-12-19, commit
    2689049) enter the per-bin and per-day statistics. metrics.py already blanks the book
    metrics in the other buckets, but volume is a plain sum that stays 0 there (e.g. the shut
    Sunday afternoons), so the volume clock would otherwise be biased low;
  * coverage itself is averaged over all buckets in the bin;
  * session means exclude ``session_name == "off"``, count trusted buckets only (D21) and are
    copied verbatim from Jeff's regenerated CSVs;
  * Jeff's D21 session table (Asia / Europe / whole New York session 09:30-16:00 via
    ``in_us_cash``) is copied verbatim from ``session_table_*.csv`` when present and checked
    against the buckets.

Series:
  ES_front, ESH5, ESM5   from ES_20250203_20250430.parquet (ES_front = ESH5 until the 2025-03-17
                         UTC date, ESM5 from it, as built by Jeff's scripts/front_month.py)
  BTC_Feb                from one/S42078358.parquet, rows with symbol S42078358_front (the
                         S42078358 rows in that file are the same buckets stored twice)
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

CHICAGO = "America/Chicago"
MIN_COVERAGE = 0.5  # D21: a bucket counts only if its book was trusted for at least half of its time
METRICS = ["spread_bp", "spread_ticks", "depth1_bid", "depth5_bid", "depth5_ask", "imbalance5", "rv_bp", "volume"]
METRIC_INFO = {
    "spread_bp": {"label": "Spread (bp)", "unit": "bp of mid", "description": "Time-weighted (ask1 - bid1) / mid x 1e4", "log": True, "decimals": 4},
    "spread_ticks": {"label": "Spread (ticks)", "unit": "ticks", "description": "Time-weighted (ask1 - bid1) / tick", "log": True, "decimals": 4},
    "depth1_bid": {"label": "Top-of-Book Bid Depth", "unit": "contracts", "description": "Time-weighted displayed size at the best bid", "log": True, "decimals": 3},
    "depth5_bid": {"label": "5-Level Bid Depth", "unit": "contracts", "description": "Time-weighted displayed size, bid levels 1-5", "log": True, "decimals": 2},
    "depth5_ask": {"label": "5-Level Ask Depth", "unit": "contracts", "description": "Time-weighted displayed size, ask levels 1-5", "log": True, "decimals": 2},
    "imbalance5": {"label": "5-Level Book Imbalance", "unit": "(bid-ask)/(bid+ask)", "description": "5-level depth imbalance", "log": False, "decimals": 4},
    "rv_bp": {"label": "5-Min Realized Vol (bp)", "unit": "bp per 5 min", "description": "sqrt(sum of squared log mid returns in the bucket) x 1e4", "log": True, "decimals": 3},
    "volume": {"label": "5-Min Volume", "unit": "contracts per 5 min", "description": "Traded volume from trade summaries", "log": True, "decimals": 1},
    "coverage": {"label": "Coverage", "unit": "share of bucket time with a trusted book", "description": "Mean coverage over all buckets in the bin", "log": False, "decimals": 4},
}
SESSIONS = ["asia", "europe", "europe+us", "us", "off"]
SESSION_DEFS = {
    "asia": "Tokyo 09:00-15:00 JST",
    "europe": "London 08:00-16:30 local",
    "europe+us": "London and New York cash hours overlap",
    "us": "New York 09:30-16:00 ET (= 08:30-15:00 CT)",
    "off": "Outside all three cash sessions (incl. 16:00-17:00 CT maintenance halt Mon-Thu and the 17:00 CT reopen)",
}
SERIES = [
    # key, file (relative to --buckets), symbol filter, label
    ("ES_front", "ES_20250203_20250430.parquet", "ES_front", "ES front (rolled ESH5 -> ESM5)"),
    ("ESH5", "ES_20250203_20250430.parquet", "ESH5", "ES Mar-2025 (ESH5)"),
    ("ESM5", "ES_20250203_20250430.parquet", "ESM5", "ES Jun-2025 (ESM5)"),
    ("BTC_Feb", "one/S42078358.parquet", "S42078358_front", "BTC Feb-2025 front (BTCG5, SecurityID 42078358)"),
]
SESSION_CSVS = {"ES": "session_means_ES.csv", "BTC": "session_means_BTC_Feb.csv"}
SESSION_TABLE_CSVS = {"ES": "session_table_ES.csv", "BTC": "session_table_BTC_Feb.csv"}


def trusted(df: pd.DataFrame) -> pd.Series:
    if "coverage" not in df:
        return pd.Series(True, index=df.index)
    return df["coverage"] >= MIN_COVERAGE


def r(x, nd):
    if x is None or pd.isna(x):
        return None
    v = round(float(x), nd)
    return int(v) if nd == 0 else v


def fmt_date(d) -> str:
    d = str(d)
    return f"{d[:4]}-{d[4:6]}-{d[6:]}"


def load(path: str, symbol: str) -> pd.DataFrame:
    df = pd.read_parquet(path)
    df = df[df["symbol"] == symbol].copy()
    if df.empty:
        raise SystemExit(f"{path}: no rows with symbol {symbol}")
    dup = int(df["bucket_start_ns"].duplicated().sum())
    if dup:
        raise SystemExit(f"{path} {symbol}: {dup} duplicate bucket timestamps")
    ct = pd.to_datetime(df["bucket_start_utc"], utc=True).dt.tz_convert(CHICAGO)
    df["ct_bin"] = (ct.dt.hour * 12 + ct.dt.minute // 5).astype(int)
    return df.sort_values("bucket_start_ns").reset_index(drop=True)


def clock(df: pd.DataFrame) -> dict:
    out = {k: [] for k in ("time_ct", "hour_ct", "session", "session_share", "n_buckets", "n_days", "coverage", "in_us_cash_share", "halt_share")}
    for m in METRICS:
        out[m] = {s: [] for s in ("mean", "median", "p25", "p75", "n")}
    groups = {b: x for b, x in df.groupby("ct_bin")}
    for b in range(288):
        mins = b * 5
        out["time_ct"].append(f"{mins // 60:02d}:{mins % 60:02d}")
        out["hour_ct"].append(round(mins / 60, 4))
        x = groups.get(b)
        if x is None:
            for k in ("session", "session_share", "coverage", "in_us_cash_share", "halt_share"):
                out[k].append(None)
            out["n_buckets"].append(0)
            out["n_days"].append(0)
            for m in METRICS:
                for s in out[m]:
                    out[m][s].append(0 if s == "n" else None)
            continue
        vc = x["session_name"].value_counts()
        best = max(vc.values)
        cands = [s for s in vc.index if vc[s] == best]
        top = sorted(cands, key=lambda s: SESSIONS.index(s) if s in SESSIONS else 9)[0]
        out["session"].append(top)
        out["session_share"].append(round(float(best) / len(x), 4))
        out["n_buckets"].append(int(len(x)))
        out["n_days"].append(int(x["date"].nunique()))
        out["coverage"].append(r(x["coverage"].mean(), 4))
        out["in_us_cash_share"].append(r(x["in_us_cash"].mean(), 4))
        out["halt_share"].append(r(x["maintenance_halt"].mean(), 4))
        xt = x[trusted(x)]
        for m in METRICS:
            v = xt[m].dropna()
            nd = METRIC_INFO[m]["decimals"]
            out[m]["n"].append(int(len(v)))
            for s, val in (("mean", v.mean()), ("median", v.median()), ("p25", v.quantile(0.25)), ("p75", v.quantile(0.75))):
                out[m][s].append(r(val, nd) if len(v) else None)
    return out


def daily(df: pd.DataFrame, key: str) -> list:
    rows = []
    for d, x in df.groupby("date"):
        row = {
            "date": fmt_date(d),
            "series": key,
            "contract": sorted(x["contract"].unique())[0] if "contract" in x else None,
            "buckets": int(len(x)),
            "coverage_mean": r(x["coverage"].mean(), 4),
            "volume_total": r(x["volume"].sum(), 0),
        }
        xt = x[trusted(x)]
        row["buckets_trusted"] = int(len(xt))
        row["volume_trusted_mean"] = r(xt["volume"].mean(), 1) if len(xt) else None
        for m in ("spread_bp", "depth5_bid", "rv_bp"):
            v = xt[m].dropna()
            row[m + "_median"] = r(v.median(), 4) if len(v) else None
            row[m + "_mean"] = r(v.mean(), 4) if len(v) else None
        rows.append(row)
    return rows


def series_meta(df: pd.DataFrame, label: str, file: str, symbol: str) -> dict:
    per_date = df.groupby("date")["coverage"].mean()
    contracts = {}
    if "contract" in df:
        for c, x in df.groupby("contract"):
            contracts[c] = [fmt_date(x["date"].min()), fmt_date(x["date"].max()), int(x["date"].nunique())]
    return {
        "label": label,
        "source_file": file,
        "source_symbol": symbol,
        "security_ids": sorted(int(s) for s in df["security_id"].unique()),
        "tick": sorted(float(t) for t in df["tick"].unique()),
        "first_utc_date": fmt_date(df["date"].min()),
        "last_utc_date": fmt_date(df["date"].max()),
        "utc_dates": int(df["date"].nunique()),
        "dates_mean_coverage_above_half": int((per_date > 0.5).sum()),
        "buckets": int(len(df)),
        "buckets_with_spread": int(df["spread_bp"].notna().sum()),
        "mean_coverage": r(df["coverage"].mean(), 4),
        "contracts_by_utc_date": contracts,
    }


def read_session_csv(path: str) -> list:
    s = pd.read_csv(path)
    return [{
        "metric": rec["metric"], "symbol": rec["symbol"], "session": rec["session_name"],
        "count": int(rec["count"]), "mean": float(rec["mean"]), "median": float(rec["median"]), "std": float(rec["std"]),
    } for rec in s.to_dict("records")]


def verify_session_means(df: pd.DataFrame, rows: list, symbol: str) -> float:
    """Recompute Jeff's session means from the buckets and return the max abs difference."""
    worst = 0.0
    d = df[trusted(df)]
    d = d[d["session_name"] != "off"]
    for rec in rows:
        if rec["symbol"] != symbol:
            continue
        v = d[d["session_name"] == rec["session"]][rec["metric"]].dropna()
        if len(v) != rec["count"]:
            raise SystemExit(f"session count mismatch {symbol} {rec['metric']} {rec['session']}: {len(v)} vs {rec['count']}")
        worst = max(worst, abs(float(v.mean()) - rec["mean"]), abs(float(v.median()) - rec["median"]))
    return worst


def read_session_table(path: str) -> list:
    s = pd.read_csv(path)
    return [{
        "symbol": rec["symbol"], "session": rec["session"], "metric": rec["metric"], "count": int(rec["count"]),
        "mean": None if pd.isna(rec["mean"]) else float(rec["mean"]),
        "median": None if pd.isna(rec["median"]) else float(rec["median"]),
    } for rec in s.to_dict("records")]


def verify_session_table(df: pd.DataFrame, rows: list, symbol: str) -> float:
    # Recompute Jeff's D21 session table (US = whole New York session) and return the max abs difference.
    worst = 0.0
    d = df[trusted(df)]
    us = d["in_us_cash"].astype(bool)
    for rec in rows:
        if rec["symbol"] != symbol:
            continue
        m = d["session_name"] == rec["session"] if rec["session"] in ("asia", "europe") else us
        v = d.loc[m, rec["metric"]].dropna()
        if len(v) != rec["count"]:
            raise SystemExit(f"session table count mismatch {symbol} {rec['metric']} {rec['session']}: {len(v)} vs {rec['count']}")
        if len(v) and rec["mean"] is not None:
            worst = max(worst, abs(float(v.mean()) - rec["mean"]), abs(float(v.median()) - rec["median"]))
    return worst


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--buckets", default="/student_work/jiafeng4/buckets")
    ap.add_argument("--out", default="/student_work/ziw5/liqclock/liquidity_clocks.json")
    a = ap.parse_args(argv)

    cache, clocks, meta_series, daily_rows, checks = {}, {}, {}, [], {}
    for key, file, symbol, label in SERIES:
        df = cache.setdefault((file, symbol), load(os.path.join(a.buckets, file), symbol))
        clocks[key] = clock(df)
        meta_series[key] = series_meta(df, label, file, symbol)
        daily_rows.extend(daily(df, key))

    session_means = {grp: read_session_csv(os.path.join(a.buckets, csv)) for grp, csv in SESSION_CSVS.items()}
    session_table = {}
    for grp, csv in SESSION_TABLE_CSVS.items():
        p = os.path.join(a.buckets, csv)
        if os.path.exists(p):
            session_table[grp] = read_session_table(p)
    table_checks = {}
    for key, file, symbol, _ in SERIES:
        grp = "BTC" if key == "BTC_Feb" else "ES"
        if grp in session_table:
            table_checks[key] = verify_session_table(cache[(file, symbol)], session_table[grp], symbol)
    for key, file, symbol, _ in SERIES:
        rows = session_means["BTC" if key == "BTC_Feb" else "ES"]
        checks[key] = verify_session_means(cache[(file, symbol)], rows, symbol)
    # the S42078358 rows: confirm they are the front buckets stored twice
    btc_raw = pd.read_parquet(os.path.join(a.buckets, "one/S42078358.parquet"))
    btc_dup = btc_raw[btc_raw["symbol"] == "S42078358"]
    checks["BTC_S42078358_rows_are_exact_duplicates"] = bool(
        len(btc_dup) == 2 * btc_dup["bucket_start_ns"].nunique()
        and int(btc_dup.drop(columns=["symbol"]).duplicated().sum()) == int(btc_dup["bucket_start_ns"].nunique()))

    es = clocks["ES_front"]
    bands, start = [], 0
    for b in range(1, 289):
        if b == 288 or es["session"][b] != es["session"][start]:
            bands.append({"session": es["session"][start], "start_ct": es["time_ct"][start],
                          "end_ct": es["time_ct"][b] if b < 288 else "24:00", "start_bin": start, "end_bin": b})
            start = b
    cash = [b for b in range(288) if (es["in_us_cash_share"][b] or 0) > 0.5]

    out = {
        "meta": {
            "title": "Intraday liquidity clocks: CME E-mini S&P 500 (ES) vs CME Bitcoin futures (BTC)",
            "source": "Jiafeng (Jeff) Li's MDP 3.0 bucket pipeline; 5-minute buckets aggregated on the UIUC lab VM",
            "source_dir": "/student_work/jiafeng4/buckets/",
            "source_files": ["ES_20250203_20250430.parquet", "one/S42078358.parquet", "session_means_ES.csv", "session_means_BTC_Feb.csv"]
                              + [c for g, c in SESSION_TABLE_CSVS.items() if g in session_table],
            "trusted_book_rule": "D21 (Jeff, 2026-12-19): per-bin clock statistics, per-day statistics and session means count only buckets with coverage >= 0.5; coverage is averaged over all buckets",
            "session_table_definitions": {
                "asia": "Tokyo 09:00-15:00",
                "europe": "London from 08:00 local until New York opens",
                "us": "whole New York session 09:30-16:00 (in_us_cash), morning overlap included",
            },
            "timezone": CHICAGO,
            "bin_minutes": 5,
            "bins": 288,
            "session_definitions": SESSION_DEFS,
            "us_cash_band_ct": [es["time_ct"][cash[0]], es["time_ct"][cash[-1] + 1] if cash[-1] + 1 < 288 else "24:00"],
            "maintenance_halt_ct": "16:00-17:00 CT, Monday-Thursday",
            "globex_reopen_ct": "17:00 CT",
            "session_bands_es_front_modal": bands,
            "dst_note": "Bins use America/Chicago local time, so they are DST-aware across the 2025-03-09 US spring-forward. "
                        "London/Tokyo cash hours move by one hour on the Chicago clock between the US and UK/EU DST switches; "
                        "the per-bucket session_name column is exact and each bin's session is its modal label.",
            "nan_note": "Buckets with coverage < 0.5 carry NaN book metrics in Jeff's pipeline, but their volume stays 0; statistics use trusted buckets (coverage >= 0.5) only (D21). "
                        "The date column is the UTC calendar date, so weekend/holiday fragments appear as low-coverage dates.",
            "metrics": METRIC_INFO,
            "series": meta_series,
            "session_means_check_max_abs_diff": {k: (v if isinstance(v, bool) else float(f"{v:.3g}")) for k, v in checks.items()},
            "session_table_check_max_abs_diff": {k: float(f"{v:.3g}") for k, v in table_checks.items()},
        },
        "clocks": clocks,
        "session_means": session_means,
        "session_table": session_table,
        "daily": daily_rows,
    }
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(out, f, separators=(",", ":"), allow_nan=False)
    print(f"written {a.out} ({os.path.getsize(a.out):,} bytes)")
    for k, v in meta_series.items():
        print(k, {kk: v[kk] for kk in ("first_utc_date", "last_utc_date", "utc_dates", "dates_mean_coverage_above_half", "buckets", "contracts_by_utc_date")})
    print("checks", checks)
    print("table checks", table_checks)
    print("bands", [(b["session"], b["start_ct"], b["end_ct"]) for b in bands], "cash", out["meta"]["us_cash_band_ct"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
