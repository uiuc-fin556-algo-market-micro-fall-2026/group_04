"""How much of a day does the learn-mode book bootstrap cover, and how often does it lose trust?

Evidence for the open decision in docs/decisions.md D15. The replay runs once per contract in learn mode
with the smallest threshold; every other threshold is evaluated afterwards from the recorded trail, so the
numbers for different thresholds come from the same reconstructed book.

    python scripts/bootstrap_sensitivity.py --entries /dev/shm/jf/entries --root /db_pcaps/glbx_pcaps \
        --dates 20250203 --contracts ESH5:5002:0.25 ESM5:4916:0.25 --thresholds 10 30 100 300 1000

Per contract and threshold: mean coverage over the day's 5-minute buckets, share of buckets that pass the
50 % coverage gate, minutes until the book is first trusted, how often trust is lost afterwards, and coverage
by session. Two threshold-independent checks are printed once per contract: the share of level checks that
disagreed with the feed's own MDPriceLevel, and the share of trades that lie outside the quote that prevailed
just before them (a wrong book shows up there). The numbers are evidence for a decision, not the decision.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # run from anywhere

from src.mdp3.book import EV, BookReplay  # noqa: E402
from src.mdp3.metrics import bucket_metrics  # noqa: E402
from src.mdp3.sessions import label_sessions  # noqa: E402
from src.pipeline.build_buckets import load_entries, only_sid  # noqa: E402
from src.pipeline.run_all import _dates, _files_for  # noqa: E402

BUCKET_NS = 5 * 60 * 10 ** 9


def trade_check(res) -> tuple[int, int]:
    """(trades with a prior quote, trades outside that quote). The quote is the last one strictly before the
    trade, so the book update that the trade itself causes is not compared with the trade."""
    ev, tr = res.events, res.trades
    if len(ev) == 0 or len(tr) == 0:
        return 0, 0
    k = np.searchsorted(ev[:, EV["ts_ns"]], tr[:, 0], side="left") - 1
    ok = k >= 0
    k, px = k[ok], tr[ok, 1]
    bid, ask = ev[k, EV["bid_px"]], ev[k, EV["ask_px"]]
    has_quote = (bid > 0) & (ask > 0)
    outside = has_quote & ((px < bid) | (px > ask))
    return int(has_quote.sum()), int(outside.sum())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--entries", required=True)
    ap.add_argument("--root", required=True, help="pcap root; only used to list the files of the date")
    ap.add_argument("--dates", required=True)
    ap.add_argument("--contracts", nargs="+", required=True, help="SYMBOL:SECURITYID:TICK")
    ap.add_argument("--thresholds", nargs="+", type=int, default=[10, 30, 100, 300, 1000])
    ap.add_argument("--depth", type=int, default=5)
    a = ap.parse_args(argv)

    dates = _dates(a.dates)
    d_prev = (dt.date(int(dates[0][:4]), int(dates[0][4:6]), int(dates[0][6:])) - dt.timedelta(days=1)).strftime("%Y%m%d")
    warm = _files_for(a.root, [d_prev], 2100, 2359)   # previous evening from 21:00 UTC: the session reset
    body = _files_for(a.root, dates)
    names = [os.path.basename(f)[:-len(".pcap.zst")] + ".npz" for f in warm + body]
    files = [f for f in (os.path.join(a.entries, n) for n in names) if os.path.exists(f)]
    print(f"[bootstrap_sensitivity] {dates[0]}..{dates[-1]}: {len(files)} entry files ({len(warm)} warm-up), "
          f"{len(names) - len(files)} missing", flush=True)
    ents = load_entries(files)
    if len(ents["book"]) == 0:
        print("no book entries")
        return 1
    last_ts = int(max(ents["book"][:, 0].max(), ents["trade"][:, 0].max() if len(ents["trade"]) else 0))
    t_end = -(-last_ts // BUCKET_NS) * BUCKET_NS

    for spec in a.contracts:
        symbol, sid, tick = spec.split(":")
        t0 = time.perf_counter()
        mine = only_sid(ents, int(sid))
        t_start = int(mine["book"][:, 0].min()) // BUCKET_NS * BUCKET_NS if len(mine["book"]) else 0
        res = BookReplay(int(sid), depth_levels=a.depth, bootstrap="learn", learn_streak=1).replay(
            mine["book"], mine["trade"], mine["reset"], mine["status"], mine["snap"], t_end=t_end)
        elapsed = time.perf_counter() - t0
        n_tr, n_out = trade_check(res)
        checks = max(1, res.n_learn_checks)
        print(f"\n== {symbol} (sid {sid}) ==  replay {elapsed:.0f} s | book msgs {res.n_book_msgs:,} | RptSeq gaps {len(res.gaps)} | "
              f"dup/old {res.n_dup_or_old:,} | level checks {res.n_learn_checks:,}, messages that disagreed {res.n_learn_mismatch:,} "
              f"({100.0 * res.n_learn_mismatch / checks:.3f}%) | trades {len(res.trades):,} | trades outside the prior quote "
              f"{n_out:,} / {n_tr:,} ({100.0 * n_out / max(1, n_tr):.4f}%)", flush=True)
        print(f"{'K':>6} {'cov_mean':>9} {'buckets>=50%':>13} {'first_trust_min':>16} {'trust_lost':>11} {'trusted_events':>15}  coverage by session")
        ev_ts = res.events[:, EV["ts_ns"]] if len(res.events) else np.zeros(0, np.int64)
        for k in a.thresholds:
            r = copy.copy(res)
            r.invalid = res.invalid_for_streak(k)
            df = bucket_metrics(r, t_start, t_end, bucket_ns=BUCKET_NS, tick=float(tick))
            by = df["coverage"].groupby(label_sessions(df["bucket_start_ns"].to_numpy())["session_name"].to_numpy()).mean()
            # an invalid interval that closes before the end of the day marks the start of trust; the last,
            # open-ended one does not
            first = next((iv[1] for iv in r.invalid if iv[0] < iv[1] < t_end), None)
            lost = sum(1 for iv in r.invalid[1:] if iv[1] > iv[0])
            untrusted_events = sum(int(np.searchsorted(ev_ts, iv[1], "left") - np.searchsorted(ev_ts, iv[0], "left")) for iv in r.invalid)
            print(f"{k:>6} {df['coverage'].mean():>9.4f} {(df['coverage'] >= 0.5).mean():>13.3f} "
                  f"{(float('nan') if first is None else (first - t_start) / 60e9):>16.1f} {lost:>11d} "
                  f"{len(res.events) - untrusted_events:>15,}  " + "  ".join(f"{s}={v:.3f}" for s, v in by.items()), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
