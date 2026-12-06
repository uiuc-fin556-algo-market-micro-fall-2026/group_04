"""build: entry files (in time order) -> MBP book replay -> per-bucket liquidity metrics -> Parquet.

    python -m src.pipeline.build_buckets --entries /student_work/jiafeng4/entries --sid 5002 --symbol ESH5 \
        --tick 0.25 --files a.npz b.npz ... --out /student_work/jiafeng4/buckets/ESH5_20250203.parquet

Book state carries across the files you pass, so pass a whole trading day from the evening before: the Globex
session starts at 17:00 Chicago = 22:00 UTC (CDT) / 23:00 UTC (CST) on the *previous* calendar day. run_all build
adds the previous evening's files for you. The book is learned from the first update (bootstrap "learn", the
default, docs/decisions.md D15): this capture carries no reset marker, so the first messages of a day are
untrusted; the coverage file says how many and from when the book was trusted.

Outputs: <out>.parquet (one row per 5-minute UTC bucket) and <out>.coverage.json (invalid intervals,
gaps, counters) next to it.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import time

import numpy as np
import pandas as pd

from src.mdp3.book import BookReplay
from src.mdp3.metrics import bucket_metrics
from src.mdp3.sessions import label_sessions


def load_entries(files):
    """Concatenate the arrays of the entry files (in time order). Message ids restart at 0 in every file, so
    file k's ids are shifted by k << 32: otherwise the last message of one file and the first of the next
    could share an id and be replayed as a single message."""
    parts = {k: [] for k in ("book", "trade", "reset", "status", "snap", "gap")}
    for k_file, f in enumerate(files):
        with np.load(f) as z:
            for k in parts:
                a = np.asarray(z[k])
                if k in ("book", "trade") and len(a):
                    a[:, 1] += k_file << 32  # msg_id
                parts[k].append(a)
    return {k: (np.concatenate(v) if v else np.empty((0, 0), np.int64)) for k, v in parts.items()}


# position of SecurityID in each row type (BOOK_COLS, TRADE_COLS, STATUS_COLS, SNAP_COLS in extract.py)
SID_COL = {"book": 7, "trade": 7, "status": 4, "snap": 4}


def only_sid(ents: dict, sid: int) -> dict:
    """Keep only this instrument's rows. One entries directory may hold several target SecurityIDs
    (extract --sids a b ...); the replay assumes a single instrument per run."""
    sid = int(sid)
    out = dict(ents)
    for k, col in SID_COL.items():
        arr = ents[k]
        if len(arr):
            out[k] = arr[arr[:, col] == sid]
    return out


def build(files, sid: int, symbol: str, tick: float, out: str, depth: int = 5, bucket_min: int = 5, min_coverage: float = 0.5,
          bootstrap: str = "learn", learn_streak: int = 100) -> dict:
    t0 = time.perf_counter()
    ents = only_sid(load_entries(files), sid)
    book = ents["book"]
    if len(book) == 0:
        raise SystemExit(f"no book entries for sid {sid} in {len(files)} files")
    t_start = int(book[:, 0].min()) // (bucket_min * 60 * 10**9) * (bucket_min * 60 * 10**9)
    last_ts = int(max(book[:, 0].max(), ents["trade"][:, 0].max() if len(ents["trade"]) else 0))
    bk = bucket_min * 60 * 10**9
    t_end = -(-last_ts // bk) * bk  # round up to the bucket boundary so the last partial bucket exists
    rp = BookReplay(sid, depth_levels=depth, bootstrap=bootstrap, learn_streak=learn_streak).replay(
        book, ents["trade"], ents["reset"], ents["status"], ents["snap"], t_end=t_end, gaps=ents["gap"])
    df = bucket_metrics(rp, t_start, t_end, bucket_ns=bucket_min * 60 * 10**9, tick=tick, min_coverage=min_coverage)
    sess = label_sessions(df["bucket_start_ns"].to_numpy())
    for c in ("session", "session_name", "in_us_cash", "maintenance_halt"):
        df[c] = sess[c].to_numpy()
    df.insert(0, "symbol", symbol)
    df.insert(1, "security_id", sid)
    df["tick"] = tick
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    df.to_parquet(out, index=False)
    cov = dict(symbol=symbol, security_id=sid, tick=tick, files=[os.path.basename(f) for f in files],
               invalid_intervals_detail=[(int(a), int(b), r) for a, b, r in rp.invalid],
               gaps_detail=[(int(a), int(b), int(c)) for a, b, c in rp.gaps], **rp.summary(),
               first_ts=int(t_start), last_ts=int(t_end), seconds=round(time.perf_counter() - t0, 1))
    with open(os.path.splitext(out)[0] + ".coverage.json", "w", encoding="utf-8") as fh:
        json.dump(cov, fh, indent=1)
    return cov


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--entries", help="directory with *.npz from extract_file")
    ap.add_argument("--files", nargs="*", help="explicit npz files in time order (overrides --entries)")
    ap.add_argument("--sid", type=int, required=True)
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--tick", type=float, required=True, help="minimum price increment in points (ES 0.25, ZN 1/64, CL 0.01)")
    ap.add_argument("--depth", type=int, default=5)
    ap.add_argument("--bucket-min", type=int, default=5)
    ap.add_argument("--min-coverage", type=float, default=0.5)
    ap.add_argument("--out", required=True, help="output .parquet path")
    ap.add_argument("--bootstrap", choices=("reset", "learn"), default="learn",
                    help="learn (default): the book is learned from the first update and trusted once the feed's own "
                         "level numbers confirm every level (captures without reset markers, D15). "
                         "reset: trust the book only after a ChannelReset4 re-send / J entry / snapshot")
    ap.add_argument("--learn-streak", type=int, default=100,
                    help="learn mode: messages in a row with agreeing level numbers, per side, before the book is trusted")
    a = ap.parse_args(argv)
    files = a.files or sorted(glob.glob(os.path.join(a.entries, "*.npz")))
    cov = build(files, a.sid, a.symbol, a.tick, a.out, a.depth, a.bucket_min, a.min_coverage, a.bootstrap, a.learn_streak)
    print(json.dumps(cov, indent=1))


if __name__ == "__main__":
    main()
