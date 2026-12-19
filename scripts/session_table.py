#!/usr/bin/env python3
"""Print the session table of one or more bucket tables: count, mean and median per cash session, trusted buckets only.

    python scripts/session_table.py --parquet buckets/ES_20250203_20250430.parquet --symbol ES_front
    python scripts/session_table.py --parquet buckets/one/S42078358.parquet --symbol S42078358_front --markdown

Asia = Tokyo 09:00-15:00, Europe = London from 08:00 local until New York opens, US = New York 09:30-16:00 (the whole
session, not the afternoon-only `us` label). A bucket counts when its book was trusted for at least half of the time
(see `src.analysis.liquidity_clock.session_table`); `--min-coverage` moves that line.
"""
from __future__ import annotations

import argparse
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # run from anywhere

from src.analysis.liquidity_clock import TABLE_METRICS, session_table  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parquet", nargs="+", required=True)
    ap.add_argument("--symbol", help="one symbol of the table; default: every symbol")
    ap.add_argument("--metrics", nargs="*", default=list(TABLE_METRICS))
    ap.add_argument("--min-coverage", type=float, default=0.5)
    ap.add_argument("--markdown", action="store_true", help="a Markdown table instead of plain text")
    a = ap.parse_args(argv)
    df = pd.concat([pd.read_parquet(p) for p in a.parquet], ignore_index=True)
    if a.symbol:
        df = df[df["symbol"] == a.symbol]
        if df.empty:
            sys.exit(f"no rows for symbol {a.symbol}")
    t = session_table(df, metrics=tuple(a.metrics), min_coverage=a.min_coverage)
    if a.markdown:
        print("| " + " | ".join(t.columns) + " |")
        print("|---|" + "---|" * (len(t.columns) - 1))
        for r in t.itertuples(index=False):
            print(f"| {r.symbol} | {r.session} | {r.metric} | {r.count} | {r.mean:.3f} | {r.median:.3f} |")
    else:
        print(t.to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
