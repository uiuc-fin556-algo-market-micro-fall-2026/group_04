"""Plain sanity checks on pipeline output — the plan's "what keeps it good", as one command.

    python scripts/sanity_check.py --parquet /student_work/jiafeng4/buckets/ESH5_20250203.parquet [more.parquet ...]
    python scripts/sanity_check.py --parquet A.parquet --compare rerun_of_A.parquet   # determinism

Hard checks (exit 1):
  * spreads, depths, volume, trades, rv never negative; imbalance in [-1, 1]; coverage in [0, 1]
  * no quoted spread below one tick: on 2026-12-06 every file of the first period build had spreads and
    prices a hundred times too large (the feed's price mantissa is 1e-9 of the display unit, 0.01 points for ES,
    and the pipeline assumed 1e-9 of a point), and nothing here noticed
  * level_mismatch == 0 in every coverage.json (a non-zero value means a decoder or book-logic bug)
  * events > 0 in every coverage.json (a file whose book was never trusted is a failure, not a statistic: on
    2026-12-05 a whole trading day came out with coverage 0 and this check did not exist yet)
  * with --compare: the two Parquet files and coverage JSONs are identical (same input -> same output)
Soft checks (reported, never fail): price range, median spread and depth, volume at the opens vs lunch (the
plan expects open > lunch; the US cash open and the Globex 17:00 CT reopen are looked at separately, in
Chicago time), mean coverage.

Nothing here reads raw pcaps; it only looks at what `run_all build` wrote.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

CHICAGO = "America/Chicago"
NUMERIC = ["spread_ticks", "spread_bp", "depth1_bid", "depth1_ask", "depth5_bid", "depth5_ask",
           "imbalance1", "imbalance5", "rv_bp", "volume", "trades", "coverage", "last_px", "high_px", "low_px"]


def load(path: Path) -> tuple[pd.DataFrame, dict]:
    df = pd.read_parquet(path)
    cov_path = path.with_name(path.stem + ".coverage.json")
    cov = json.loads(cov_path.read_text(encoding="utf-8")) if cov_path.exists() else {}
    return df, cov


def check_ranges(df: pd.DataFrame) -> list[str]:
    problems = []
    for c in NUMERIC:
        if c not in df:
            continue
        v = pd.to_numeric(df[c], errors="coerce").dropna()
        if len(v) == 0:
            continue
        if c in ("imbalance1", "imbalance5") and ((v < -1) | (v > 1)).any():
            problems.append(f"{c}: {int(((v < -1) | (v > 1)).sum())} rows outside [-1, 1]")
        elif c == "coverage" and ((v < 0) | (v > 1)).any():
            problems.append(f"coverage: {int(((v < 0) | (v > 1)).sum())} rows outside [0, 1]")
        elif c not in ("imbalance1", "imbalance5", "coverage") and (v < 0).any():
            problems.append(f"{c}: {int((v < 0).sum())} negative rows (min {v.min():.4g})")
    return problems


def check_magnitudes(df: pd.DataFrame) -> list[str]:
    """A quoted spread cannot be smaller than one tick of the instrument."""
    problems = []
    if "spread_ticks" in df:
        v = pd.to_numeric(df["spread_ticks"], errors="coerce").dropna()
        if len(v) and (v < 1).any():
            problems.append(f"spread_ticks: {int((v < 1).sum())} rows below one tick (min {v.min():.4g}) - the price scale is wrong")
    return problems


def magnitudes(df: pd.DataFrame) -> str:
    """What a person should glance at before using a file: price range, median spread, median depth."""
    q = df[df["coverage"] >= 0.5] if "coverage" in df else df
    parts = []
    if "last_px" in df and df["last_px"].notna().any():
        px = df["last_px"].dropna()
        parts.append(f"price {px.iloc[0]:,.2f} .. {px.iloc[-1]:,.2f} (low {df['low_px'].min():,.2f}, high {df['high_px'].max():,.2f})")
    for c in ("spread_ticks", "spread_bp", "depth1_bid", "depth5_bid"):
        if c in q and q[c].notna().any():
            parts.append(f"median {c} {q[c].median():.4g}")
    return "; ".join(parts)


def volume_profile(df: pd.DataFrame) -> pd.DataFrame:
    """Mean volume per bucket in the two 'opens' and at lunch, Chicago time, per symbol."""
    d = df.dropna(subset=["bucket_start_utc"]).copy()
    d["ct"] = pd.to_datetime(d["bucket_start_utc"], utc=True).dt.tz_convert(CHICAGO)
    if "coverage" in d:
        d = d[d["coverage"] >= 0.5]  # untrusted buckets carry no volume anyway
    d["hm"] = d["ct"].dt.hour * 60 + d["ct"].dt.minute
    windows = {
        "globex_reopen_17:00": (17 * 60, 17 * 60 + 30),
        "us_cash_open_09:30": (9 * 60 + 30, 10 * 60),
        "lunch_11:30": (11 * 60 + 30, 12 * 60 + 30),
    }
    rows = []
    for sym, g in d.groupby("symbol"):
        r = {"symbol": sym}
        for name, (lo, hi) in windows.items():
            sub = g[(g["hm"] >= lo) & (g["hm"] < hi)]
            r[name] = float(sub["volume"].mean()) if len(sub) else float("nan")
        rows.append(r)
    return pd.DataFrame(rows)


def compare(a: Path, b: Path) -> list[str]:
    problems = []
    da, ca = load(a)
    db, cb = load(b)
    try:
        pd.testing.assert_frame_equal(da, db, check_exact=True)
    except AssertionError as e:
        problems.append(f"Parquet differs: {str(e).splitlines()[0]}")
    if ca != cb:
        problems.append("coverage.json differs")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parquet", nargs="+", required=True, type=Path)
    ap.add_argument("--compare", type=Path, help="a second Parquet that must be identical to the (single) --parquet input")
    a = ap.parse_args(argv)
    hard, soft = [], []
    frames = []
    for p in a.parquet:
        df, cov = load(p)
        frames.append(df)
        hard += [f"{p.name}: {m}" for m in check_ranges(df) + check_magnitudes(df)]
        if not cov:
            hard.append(f"{p.name}: coverage.json missing")
        elif not cov.get("events"):
            hard.append(f"{p.name}: events = 0 in coverage.json - the book was never trusted (nothing to analyse)")
        elif not cov.get("price_scale"):
            hard.append(f"{p.name}: coverage.json has no price_scale - built before 2026-12-06, when the pipeline "
                        f"assumed 1e9 raw units a point instead of reading the scale from the data (spreads and "
                        f"prices may be off by the instrument's display factor): rebuild it")
        if cov.get("level_mismatch", 0):
            hard.append(f"{p.name}: level_mismatch = {cov['level_mismatch']} (decoder/book bug)")
        ps = cov.get("price_scale")
        soft.append(f"{p.name}: coverage mean {df['coverage'].mean():.3f}, events {cov.get('events')}, gaps {cov.get('gaps')}, "
                    f"invalid intervals {cov.get('invalid_intervals')} | {magnitudes(df)} | price scale "
                    + (f"{ps:g} raw units a point" if isinstance(ps, (int, float)) and ps else "not recorded"))
    all_df = pd.concat(frames, ignore_index=True)
    prof = volume_profile(all_df)
    if len(prof):
        soft.append("volume per bucket (Chicago time):\n" + prof.to_string(index=False))
    if a.compare:
        if len(a.parquet) != 1:
            hard.append("--compare needs exactly one --parquet input")
        else:
            hard += [f"determinism: {m}" for m in compare(a.parquet[0], a.compare)]
    print("SOFT (information):")
    for s in soft:
        print("  " + s.replace("\n", "\n  "))
    if hard:
        print("\nHARD FAILURES:", file=sys.stderr)
        for h in hard:
            print("  " + h, file=sys.stderr)
        return 1
    print("\nsanity_check: all hard checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
