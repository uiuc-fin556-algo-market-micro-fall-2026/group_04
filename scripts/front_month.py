"""Join the daily bucket files of a period into one table and add the rolled front-month series.

    python scripts/front_month.py --buckets /dev/shm/jf/buckets/daily --first 20250203 --last 20250430 \\
        --roll 20250313 --contracts ESH5 ESM5 --front ES_front --out /dev/shm/jf/buckets/ES_20250203_20250430.parquet

The daily files come from scripts/build_period.sh: one <SYMBOL>_<D>_<D>.parquet per contract and calendar
date. Each was built from the previous evening onward, so its first buckets repeat the last ones of the day
before; only the buckets of date D itself (00:00-23:50 UTC) are kept, and a `date` column says which D.

The front-month series takes the first contract before the first roll date, the second one from it to the next
roll, and so on (--roll takes one date per roll, from scripts/roll_date.py; --contracts one symbol more than there
are rolls); its `contract` column says which one each row is. Those rows are copies, so the table
holds a bucket once per contract and once more in the front series.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # run from anywhere

from src.pipeline.run_all import _dates  # noqa: E402

DAY_NS = 86400 * 10 ** 9


def load_daily(buckets: str, symbol: str, first: str, last: str):
    """(rows of the symbol over the dates, dates without a file, dates with no bucket of their own)."""
    parts, no_file, empty = [], [], []
    for d in _dates(f"{first}-{last}"):
        f = os.path.join(buckets, f"{symbol}_{d}_{d}.parquet")
        if not os.path.exists(f):
            no_file.append(d)
            continue
        df = pd.read_parquet(f)
        date = dt.date(int(d[:4]), int(d[4:6]), int(d[6:]))
        t0 = int(dt.datetime(date.year, date.month, date.day, tzinfo=dt.timezone.utc).timestamp()) * 10 ** 9
        df = df[(df["bucket_start_ns"] >= t0) & (df["bucket_start_ns"] < t0 + DAY_NS)].copy()
        if df.empty:
            empty.append(d)
            continue
        df["date"] = d
        parts.append(df)
    return (pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()), no_file, empty


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--buckets", required=True, help="directory with the daily Parquet files")
    ap.add_argument("--first", required=True)
    ap.add_argument("--last", required=True)
    ap.add_argument("--roll", nargs="+", required=True, help="first date on which the next contract is the front month: one per roll, in order")
    ap.add_argument("--contracts", nargs="+", required=True, help="SYMBOL_BEFORE ... SYMBOL_LAST: one symbol more than roll dates")
    ap.add_argument("--front", required=True, help="symbol name of the rolled series")
    ap.add_argument("--out", required=True, help="output Parquet path")
    a = ap.parse_args(argv)
    if len(a.roll) != len(a.contracts) - 1:
        raise SystemExit("--roll needs one date per roll: one fewer than --contracts")
    if a.roll != sorted(a.roll) or not all(a.first <= r <= a.last for r in a.roll):
        raise SystemExit("--roll dates must lie between --first and --last, in order")

    tables = []
    for sym in a.contracts:
        df, no_file, empty = load_daily(a.buckets, sym, a.first, a.last)
        df["contract"] = sym
        tables.append(df)
        print(f"{sym}: {len(df):,} buckets on {df['date'].nunique() if len(df) else 0} dates"
              + (f"; no file for {len(no_file)} dates ({no_file[0]}..{no_file[-1]})" if no_file else "")
              + (f"; no bucket of their own on {len(empty)} dates ({', '.join(empty[:6])}{'...' if len(empty) > 6 else ''})" if empty else ""))
    windows, parts = [], []
    for i, df in enumerate(tables):
        lo = a.first if i == 0 else a.roll[i - 1]
        hi = a.roll[i] if i < len(a.roll) else None
        part = df.iloc[0:0] if df.empty else (df[(df["date"] >= lo) & (df["date"] < hi)] if hi else df[df["date"] >= lo])
        windows.append(f"{a.contracts[i]} from {lo}" + (f" until {hi}" if hi else ""))
        parts.append(part)
    front = pd.concat(parts, ignore_index=True)
    front["symbol"] = a.front
    for df in tables:
        df["symbol"] = df["contract"]
    out = pd.concat([*tables, front], ignore_index=True)
    cols = ["date", "symbol", "contract"] + [c for c in out.columns if c not in ("date", "symbol", "contract")]
    out = out[cols]
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    out.to_parquet(a.out, index=False)
    print(f"\n{a.front}: " + "; ".join(windows) + f"; {len(front):,} buckets")
    print("mean coverage by symbol (buckets with a quote of their own):")
    print(out.groupby("symbol")["coverage"].agg(["count", "mean"]).round(4).to_string())
    print(f"\nwritten: {a.out}  ({len(out):,} rows, {os.path.getsize(a.out) / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
