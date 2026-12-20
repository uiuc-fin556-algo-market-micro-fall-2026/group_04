"""Liquidity-clock figures and session tables from a joined bucket table (scripts/front_month.py).

    python scripts/liquidity_clock_figures.py --parquet /dev/shm/jf/buckets/ES_20250203_20250430.parquet \\
        --out /dev/shm/jf/figs --front ES_front --compare ESH5 ESM5 [--metrics spread_ticks depth5_bid ...]

Per metric: one figure for the front-month series and one with the contracts one above the other, plus two
tables over the buckets whose book was trusted for at least half of the time: session_means.csv (mean / median /
std of every metric per symbol and session label) and session_table.csv (the three cash sessions, US = the whole
New York session; the same table `scripts/session_table.py` prints). Every curve is a median over those buckets;
the thin red line is the mean coverage per time of day, over all of them.
"""
from __future__ import annotations

import argparse
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # run from anywhere

from src.analysis.liquidity_clock import METRICS, liquidity_clock, session_means, session_table  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parquet", required=True)
    ap.add_argument("--out", required=True, help="directory for the figures")
    ap.add_argument("--front", required=True, help="symbol of the rolled front-month series")
    ap.add_argument("--compare", nargs="*", default=[], help="symbols to show one above the other")
    ap.add_argument("--metrics", nargs="*", default=sorted(METRICS))
    a = ap.parse_args(argv)
    df = pd.read_parquet(a.parquet)
    os.makedirs(a.out, exist_ok=True)
    made = []
    for m in a.metrics:
        liquidity_clock(df, m, symbols=[a.front], save=os.path.join(a.out, f"{m}_{a.front}.png"))
        made.append(f"{m}_{a.front}.png")
        if a.compare:
            liquidity_clock(df, m, symbols=a.compare, save=os.path.join(a.out, f"{m}_{'_'.join(a.compare)}.png"))
            made.append(f"{m}_{'_'.join(a.compare)}.png")
    tables = []
    for m in a.metrics:
        t = session_means(df, m)
        t.insert(0, "metric", m)
        tables.append(t)
    pd.concat(tables, ignore_index=True).to_csv(os.path.join(a.out, "session_means.csv"), index=False)
    # the three cash sessions (US = the whole New York session), trusted buckets only
    st = []
    for m in a.metrics:
        st.append(session_table(df, metrics=(m,)))
    pd.concat(st, ignore_index=True).to_csv(os.path.join(a.out, "session_table.csv"), index=False)
    print(f"{len(made)} figures, session_means.csv and session_table.csv in {a.out}")
    for f in made:
        print("  " + f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
