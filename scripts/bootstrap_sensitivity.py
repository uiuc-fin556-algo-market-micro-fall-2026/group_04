"""How much of a day does the learn-mode book bootstrap cover, and how often does it lose trust?

Evidence for the open decision in docs/decisions.md D15. The replay runs once per contract in learn mode
with the smallest threshold; every other threshold is evaluated afterwards from the recorded trail, so the
numbers for different thresholds come from the same reconstructed book.

    python scripts/bootstrap_sensitivity.py --entries /dev/shm/jf/entries --root /db_pcaps/glbx_pcaps \
        --dates 20250203 --contracts ESH5:5002:0.25 ESM5:4916:0.25 --thresholds 10 30 100 300 1000

Per contract and threshold: mean coverage over the day's 5-minute buckets, share of buckets that pass the
50 % gate, minutes until the book is first trusted, minutes without a trusted book afterwards and how often
trust is lost, coverage by session, and the trades that lie outside the quote that prevailed just before them
with their distance beyond it (a wrong book shows up next to the quote; settlement and block trades far from
it). Once per contract, independent of the threshold: level checks that disagreed with the feed's own
MDPriceLevel, crossed books, lost packets. --disagree N prints the first N disagreeing messages with the book
as it stood afterwards. The numbers are evidence for a decision, not the decision.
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
from src.mdp3.metrics import bucket_metrics, raw_tick_size  # noqa: E402
from src.mdp3.sessions import label_sessions  # noqa: E402
from src.pipeline.build_buckets import load_entries, only_sid  # noqa: E402
from src.pipeline.run_all import _dates, trading_day_files  # noqa: E402

BUCKET_NS = 5 * 60 * 10 ** 9
ACTION = {0: "NEW", 1: "CHG", 2: "DEL", 3: "THRU", 4: "FROM", 5: "OVL", 6: "TRD"}
SCALE = [1e11]   # raw units a point of the contract being printed; set from the contract's own data (raw_tick_size)


def trade_check(res, invalid) -> dict:
    """Trades against the quote that prevailed just before them. A trade is checked when the book was trusted
    without a break from its last emitted quote up to the trade, so that quote was the prevailing one. Returns
    how many were checked and, of those outside [bid, ask], how far beyond the quote they were (in ticks of
    the instrument - raw_tick_size, not an assumed scale) and on which side: a stale book shows up next to the
    quote, trades that never cross the book (settlement trades, blocks) far from it."""
    out = dict(checked=0, outside=0, above=0, below=0, dist=[0, 0, 0, 0])
    ev, tr = res.events, res.trades
    if len(ev) == 0 or len(tr) == 0:
        return out
    rt = raw_tick_size(ev)
    if not rt:
        return out
    ts = ev[:, EV["ts_ns"]]
    k = np.searchsorted(ts, tr[:, 0], side="left") - 1  # the last quote strictly before the trade
    ok = k >= 0
    k, px, t = k[ok], tr[ok, 1], tr[ok, 0]
    inv = [(a, b) for a, b, _ in invalid if b > a]
    if inv:
        ia = np.fromiter((a for a, _ in inv), np.int64, len(inv))
        ib = np.fromiter((b for _, b in inv), np.int64, len(inv))
        # invalid intervals overlapping (quote time, trade time]: started before the trade, ended after the quote
        overlap = np.searchsorted(ia, t, side="left") - np.searchsorted(ib, ts[k], side="right")
        keep = overlap == 0
        k, px = k[keep], px[keep]
    bid, ask = ev[k, EV["bid_px"]], ev[k, EV["ask_px"]]
    has_quote = (bid > 0) & (ask > 0)
    above, below = has_quote & (px > ask), has_quote & (px < bid)
    d = np.where(above, px - ask, np.where(below, bid - px, 0)) / rt
    out.update(checked=int(has_quote.sum()), outside=int(above.sum() + below.sum()),
               above=int(above.sum()), below=int(below.sum()),
               dist=[int((d[above | below] <= 1).sum()), int(((d[above | below] > 1) & (d[above | below] <= 4)).sum()),
                     int(((d[above | below] > 4) & (d[above | below] <= 20)).sum()), int((d[above | below] > 20).sum())])
    return out


def _utc(ts: int) -> str:
    return dt.datetime.fromtimestamp(ts / 1e9, dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


def _levels(rows) -> str:
    return " ".join(f"{px / SCALE[0]:,.2f}/{sz}x{no}" for px, sz, no in rows)


def print_disagreements(log, by, n_show: int):
    total = {a: 0 for a in ACTION}
    for (_, action, _, _), n in by.items():
        total[action] = total.get(action, 0) + n
    print(f"  entries whose MDPriceLevel disagreed with the reconstructed book, by action: "
          + " | ".join(f"{ACTION[a]} {total.get(a, 0):,}" for a in (0, 1, 2)))
    print("  by (side, action, feed's level -> rank in our book), most frequent first:")
    for (is_bid, action, lvl, rank), n in sorted(by.items(), key=lambda kv: -kv[1])[:25]:
        print(f"    {'bid' if is_bid else 'ask'} {ACTION.get(action, action)} level {lvl} -> our rank {rank}: {n:,}")
    print(f"  the first {min(n_show, len(log))} disagreeing messages, with the book as it stood afterwards:")
    for i, x in enumerate(log[:n_show]):
        wrong = "; ".join(f"{'bid' if b else 'ask'} {ACTION.get(a)} level {l} @ {px / SCALE[0]:,.2f} "
                          f"(our rank {rk}, size {sz})" for b, a, l, px, rk, sz in x["entries"] if rk != l)
        print(f"    #{i + 1} {_utc(x['ts'])} UTC  rpt {x['rpt']}  {wrong}")
        print(f"        book after:  bid [{_levels(x['book'][0])}]  |  ask [{_levels(x['book'][1])}]")
        for side, msgs in x.get("before", {}).items():
            print(f"        {side} side, the last {min(8, len(msgs))} of {len(msgs)} messages with outright entries "
                  f"up to and including this one (time rpt: action level @ price sizexorders):")
            for ts, rpt, rows in msgs[-8:]:
                print(f"            {_utc(ts)[11:]} {rpt}: " + " | ".join(
                    f"{ACTION.get(a, a)} L{l if l else '-'} @{px / SCALE[0]:,.2f} {sz}x{n}" for a, l, px, sz, n in rows))
        for is_bid, px, seen in x.get("extras", [])[:6]:
            if seen is None:
                when = "never mentioned by the feed"
            else:
                when = f"last mentioned by the feed at {_utc(seen[0])[11:]} as {ACTION.get(seen[1])} L{seen[2] or '-'}"
            print(f"        pushes it down: our {'bid' if is_bid else 'ask'} {px / SCALE[0]:,.2f} - {when}")


def print_entry_counts(res):
    """How many entries of each (type, action) the day carried, and whether the level check right after a
    Delete Thru / From agreed (it takes the levels the feed no longer counts only if the action is read right)."""
    ec = res.entry_counts
    types = sorted({ty for ty, _ in ec})
    print("  entries by entry type and action: " + " ; ".join(
        f"'{t}': " + " | ".join(f"{ACTION.get(a, a)} {n:,}" for (ty, a), n in sorted(ec.items(), key=lambda kv: kv[0][1]) if ty == t)
        for t in types))
    ab = res.after_batch
    print("  first level check after a Delete Thru / From on that side: "
          + " ; ".join(f"{ACTION[a]}: agreed {ab.get((a, True), 0):,}, disagreed {ab.get((a, False), 0):,}" for a in (3, 4)))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--entries", required=True)
    ap.add_argument("--root", required=True, help="pcap root; only used to list the files of the date")
    ap.add_argument("--dates", required=True)
    ap.add_argument("--contracts", nargs="+", required=True, help="SYMBOL:SECURITYID:TICK")
    ap.add_argument("--thresholds", nargs="+", type=int, default=[10, 30, 100, 300, 1000])
    ap.add_argument("--depth", type=int, default=5)
    ap.add_argument("--book-levels", type=int, default=10,
                    help="levels kept on each side of the book (MBP10: 10). A large number keeps every level ever seen")
    ap.add_argument("--disagree", type=int, default=0, help="print this many disagreeing messages (with the book)")
    a = ap.parse_args(argv)

    dates = _dates(a.dates)
    files, n_warm, n_missing = trading_day_files(a.root, a.entries, dates)
    print(f"[bootstrap_sensitivity] {dates[0]}..{dates[-1]}: {len(files)} entry files ({n_warm} warm-up), "
          f"{n_missing} missing", flush=True)
    ents = load_entries(files)
    if len(ents["book"]) == 0:
        print("no book entries")
        return 1

    for spec in a.contracts:
        symbol, sid, tick = spec.split(":")
        t0 = time.perf_counter()
        mine = only_sid(ents, int(sid))
        if not len(mine["book"]):
            print(f"\n== {symbol} (sid {sid}) == no book messages")
            continue
        t_start = int(mine["book"][:, 0].min()) // BUCKET_NS * BUCKET_NS
        last_ts = int(max(mine["book"][:, 0].max(), mine["trade"][:, 0].max() if len(mine["trade"]) else 0))
        t_end = -(-last_ts // BUCKET_NS) * BUCKET_NS
        log = [] if a.disagree else None
        res = BookReplay(int(sid), depth_levels=a.depth, bootstrap="learn", learn_streak=1, book_levels=a.book_levels,
                         disagree_log=log, max_disagree=a.disagree).replay(
            mine["book"], mine["trade"], mine["reset"], mine["status"], mine["snap"], t_end=t_end, gaps=mine["gap"])
        elapsed = time.perf_counter() - t0
        rt = raw_tick_size(res.events)
        SCALE[0] = rt / float(tick) if rt else 1e11
        print(f"  price scale read from the data: one tick of {tick} = {rt:,} raw units, i.e. {SCALE[0]:g} raw units a point"
              + ("" if rt else "  (fewer than two distinct prices: fallback)"))
        checks = max(1, res.n_learn_checks)
        print(f"\n== {symbol} (sid {sid}) ==  replay {elapsed:.0f} s | book levels kept {a.book_levels} | book msgs {res.n_book_msgs:,} | repeated/old "
              f"{res.n_dup_or_old:,} | lost packets that cost this instrument an update: {len(res.gaps):,} "
              f"(channel gaps that did not: {res.n_gaps_not_ours:,})\n"
              f"  level checks {res.n_learn_checks:,}; entries that disagreed {sum(res.learn_mismatch_by.values()):,} "
              f"({100.0 * sum(res.learn_mismatch_by.values()) / checks:.4f}%) in {res.n_learn_mismatch:,} messages "
              f"({100.0 * res.n_learn_mismatch / max(1, res.n_book_msgs):.3f}% of book msgs) | crossed books "
              f"{res.n_learn_crossed:,}", flush=True)
        print_entry_counts(res)
        if a.disagree:
            print_disagreements(log, res.learn_mismatch_by, a.disagree)
        print(f"  {'K':>6} {'cov_mean':>9} {'buckets>=50%':>13} {'first_trust_min':>16} {'trust_lost':>11} {'untrusted_min':>14} "
              f"{'trusted_events':>15} {'trades outside the prior quote':>44}  coverage by session")
        ev_ts = res.events[:, EV["ts_ns"]] if len(res.events) else np.zeros(0, np.int64)
        mid_k = a.thresholds[len(a.thresholds) // 2]
        longest = []
        for k in a.thresholds:
            r = copy.copy(res)
            r.invalid = res.invalid_for_streak(k)
            df = bucket_metrics(r, t_start, t_end, bucket_ns=BUCKET_NS, tick=float(tick))
            by = df["coverage"].groupby(label_sessions(df["bucket_start_ns"].to_numpy())["session_name"].to_numpy()).mean()
            # an invalid interval that closes before the end of the day marks the start of trust; the last,
            # open-ended one does not
            lost = sum(1 for iv in r.invalid[1:] if iv[1] > iv[0])
            untrusted = sum(max(0, min(iv[1], t_end) - max(iv[0], t_start)) for iv in r.invalid) / 60e9
            inside = np.zeros(len(ev_ts), dtype=bool)
            for a_, b_, _ in r.invalid:
                inside[np.searchsorted(ev_ts, a_, "left"):np.searchsorted(ev_ts, b_, "left")] = True
            untrusted_events = int(inside.sum())
            first = int(ev_ts[~inside][0]) if (~inside).any() else None   # the first trusted quote
            tc = trade_check(res, r.invalid)
            outside = (f"{tc['outside']:,} / {tc['checked']:,}  above {tc['above']:,}, below {tc['below']:,}  "
                       f"ticks beyond: {'/'.join(f'{x:,}' for x in tc['dist'])}")
            print(f"  {k:>6} {df['coverage'].mean():>9.4f} {(df['coverage'] >= 0.5).mean():>13.3f} "
                  f"{(float('nan') if first is None else (first - t_start) / 60e9):>16.1f} {lost:>11d} {untrusted:>14.1f} "
                  f"{len(res.events) - untrusted_events:>15,} {outside:>44}  "
                  + "  ".join(f"{s}={v:.3f}" for s, v in by.items()), flush=True)
            if k == mid_k:
                longest = sorted((iv for iv in r.invalid[1:] if iv[1] > iv[0]), key=lambda iv: iv[1] - iv[0], reverse=True)[:8]
        print(f"  trades outside the prior quote, distance in ticks beyond it: up to 1 / 2-4 / 5-20 / more than 20. "
              f"Longest untrusted intervals at K={mid_k} "
              f"after the first trust (start UTC, seconds, reason):")
        for a_, b_, r_ in longest:
            print(f"    {_utc(a_)}  {(b_ - a_) / 1e9:9.1f} s  {r_}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
