"""Print what is in a bucket file: the range of every metric, a few buckets, and the day's OHLC and volume.

    python scripts/bucket_peek.py --parquet <file.parquet> [--at 14:30 20:30] [--own-date]

A sanity check can tell that nothing is negative; it cannot tell that a spread of 100 ticks or a price ten
times too large is wrong. Look at the numbers before anyone else does. --own-date keeps only the buckets of
the date in the file name (a daily file starts with the previous evening, the warm-up of the book).
"""
from __future__ import annotations

import argparse
import os
import re
import sys

import numpy as np
import pandas as pd

QUOTES = ["spread_ticks", "spread_bp", "depth1_bid", "depth1_ask", "depth5_bid", "depth5_ask", "imbalance1", "imbalance5", "rv_bp"]
TRADES = ["last_px", "high_px", "low_px", "volume", "trades"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parquet", required=True)
    ap.add_argument("--at", nargs="*", default=[], help="UTC times HH:MM of buckets to print")
    ap.add_argument("--own-date", action="store_true")
    a = ap.parse_args(argv)
    df = pd.read_parquet(a.parquet)
    m = re.search(r"_(\d{8})_(\d{8})\.parquet$", os.path.basename(a.parquet))
    if a.own_date and m:
        day = pd.Timestamp(f"{m.group(2)[:4]}-{m.group(2)[4:6]}-{m.group(2)[6:]}T00:00:00Z")
        df = df[(df["bucket_start_utc"] >= day) & (df["bucket_start_utc"] < day + pd.Timedelta(days=1))]
    print(f"== {os.path.basename(a.parquet)}: {len(df)} buckets, {df['bucket_start_utc'].min()} .. {df['bucket_start_utc'].max()}  "
          f"symbol {df['symbol'].iloc[0] if len(df) else '-'}  tick {df['tick'].iloc[0] if len(df) else '-'}")
    q = df["coverage"] >= 0.5
    print(f"coverage >= 0.5 in {int(q.sum())} of {len(df)} buckets")
    cols = [c for c in QUOTES if c in df.columns]
    if len(df):
        stats = df.loc[q, cols].quantile([0.01, 0.5, 0.99]).T
        stats["min"] = df.loc[q, cols].min()
        stats["max"] = df.loc[q, cols].max()
        print("\nquotes (buckets with coverage >= 0.5):        min        1%      median        99%        max")
        print(stats.round(4).to_string())
        t = df[df["volume"] > 0]
        if len(t):
            print(f"\ntrades: {int(df['volume'].sum()):,} contracts in {int(df['trades'].sum()):,} trades; first {t['last_px'].iloc[0]:,.2f}, "
                  f"last {t['last_px'].iloc[-1]:,.2f}, high {df['high_px'].max():,.2f}, low {df['low_px'].min():,.2f}")
            print(f"size of a trade: median {df.loc[df['volume'] > 0, 'volume'].sum() / max(1, df['trades'].sum()):.1f} contracts")
    for at in a.at:
        hh, mm = at.split(":")
        d0 = df["bucket_start_utc"].dt
        row = df[(d0.dt.hour == int(hh)) & (d0.dt.minute == int(mm))]
        if not len(row):
            print(f"\n{at} UTC: no bucket")
            continue
        r = row.iloc[0]
        print(f"\n{r['bucket_start_utc']} ({r['session_name']}, coverage {r['coverage']:.2f}): spread {r['spread_ticks']:.2f} ticks = {r['spread_bp']:.3f} bp; "
              f"depth1 bid/ask {r['depth1_bid']:.0f}/{r['depth1_ask']:.0f}; depth5 bid/ask {r['depth5_bid']:.0f}/{r['depth5_ask']:.0f}; "
              f"imb5 {r['imbalance5']:+.3f}; rv {r['rv_bp']:.3f} bp; last {r['last_px']:,.2f} high {r['high_px']:,.2f} low {r['low_px']:,.2f}; "
              f"volume {r['volume']:,.0f} in {r['trades']:,.0f} trades; {r['n_events']:,} events")
    return 0


if __name__ == "__main__":
    sys.exit(main())
