"""RptSeq jumps between a contract's book messages: packet loss, or other message types in between?

The per-instrument RptSeq counts every message type of the instrument on its channel (MBP, MBO, implied,
statistics, trades); the entries hold only the templates the extractor keeps. So the number jumps between
consecutive book updates of one contract even when nothing was lost. Packet loss, in turn, is recorded by the
extractor on the channel's packet sequence numbers (GAP_COLS rows: ts, port, expected, got, missing). This
script lines the two up for one contract and one trading day:

  * channel gaps on the contract's port inside its span, and for each of them whether the contract's next
    message continued its RptSeq (the lost packets were not its) or did not (may be its loss);
  * every upward jump of RptSeq between consecutive messages, by size, and how many jumps have a channel
    gap between the two messages - only those can be packet loss;
  * how many of the skipped numbers are trade messages of the contract (those are in the entries);
  * jumps across a file boundary, where the per-file channel tracking cannot see a gap;
  * whether capture timestamps run backwards from one message to the next, and whether sorting the
    messages by timestamp (book before trade - the order BookReplay used until 2026-12-06) makes RptSeq run
    backwards where capture order does not.

    python scripts/rptseq_check.py --entries /dev/shm/jf/entries --root /db_pcaps/glbx_pcaps \
        --dates 20250204 --contracts ESH5:5002 ESM5:4916
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # run from anywhere

from src.mdp3.book import B, G, T  # noqa: E402
from src.pipeline.build_buckets import load_entries, only_sid  # noqa: E402
from src.pipeline.run_all import _dates, trading_day_files  # noqa: E402

BINS = [(1, 1), (2, 2), (3, 3), (4, 5), (6, 10), (11, 100), (101, 1 << 32)]
U32 = 0xFFFFFFFF
KIND = {2: "book", 3: "trade"}


def _messages(rows):
    """One row per message (the rows of one message share their msg_id)."""
    if not len(rows):
        return rows
    mid = rows[:, 1]
    return rows[np.r_[True, mid[1:] != mid[:-1]]]


def _cols(rows, kind):
    """One row per message: ts, RptSeq, file index, packet seq, sending time, transact time, kind, msg_id."""
    m = _messages(rows)
    if not len(m):
        return np.zeros((0, 8), np.int64)
    return np.c_[m[:, 0], m[:, 10], m[:, 1] >> 32, m[:, 3], m[:, 4], m[:, 5], np.full(len(m), kind, np.int64),
                 m[:, 1] & U32]


def _orders(bm, tm):
    """Book and trade messages merged two ways: in capture order (file, msg_id) - the wire order - and by
    capture timestamp with the book before the trade, the order BookReplay used until 2026-12-06."""
    both = np.r_[bm, tm]
    return both[np.lexsort((both[:, 7], both[:, 2]))], both[np.lexsort((np.arange(len(both)), both[:, 6], both[:, 0]))]


def _hist(skipped):
    return "  ".join((f"{lo}" if lo == hi else f"{lo}-{hi}" if hi < 1 << 32 else f">{lo - 1}")
                     + f": {int(((skipped >= lo) & (skipped <= hi)).sum()):,}" for lo, hi in BINS)


def _report(s, gts, trade_rpt=None):
    """Jumps of RptSeq between consecutive messages of one stream. Columns used: ts, rpt, file index."""
    ts, rpt, fidx = s[:, 0], s[:, 1], s[:, 2]
    prev, cur = rpt[:-1], rpt[1:]
    d = (cur - prev) & U32
    wrap = (prev > 0xFFFF0000) & (cur < 0x10000)
    step1 = ~wrap & (d == 1)
    back = ~wrap & (cur < prev)
    repeated = int((~wrap & (cur == prev)).sum())
    jump = ~wrap & (cur > prev) & (d > 1)
    skipped = d[jump] - 1
    in_gap = np.searchsorted(gts, ts[1:], side="right") - np.searchsorted(gts, ts[:-1], side="right")
    boundary = fidx[1:] != fidx[:-1]
    n = max(1, len(prev))
    out = [f"  +1: {int(step1.sum()):,} ({100.0 * step1.sum() / n:.2f}%) | same number: {repeated:,} | backwards: {int(back.sum()):,} | "
           f"jumps: {int(jump.sum()):,} ({100.0 * jump.sum() / n:.2f}%), {int(skipped.sum()):,} numbers skipped",
           f"    numbers skipped per jump:  {_hist(skipped)}"]
    if (jump & boundary).any():
        out.append(f"    numbers skipped per jump across a file boundary:  {_hist(skipped[boundary[jump]])}")
    out.append(f"    jumps with a channel gap between the two messages: {int((jump & (in_gap > 0)).sum()):,} (only these can be "
               f"loss) | without a gap: {int((jump & (in_gap == 0)).sum()):,}")
    out.append(f"    jumps across a file boundary: {int((jump & boundary).sum()):,} of {int(boundary.sum()):,} boundaries")
    if trade_rpt is not None and len(trade_rpt) and jump.any():
        tr = np.sort(trade_rpt)
        n_tr = np.searchsorted(tr, cur, side="left") - np.searchsorted(tr, prev, side="right")
        out.append(f"    of the skipped numbers, {int(n_tr[jump].sum()):,} are trade messages of the contract (kept in the entries)")
    return "\n".join(out)


def _backwards(name, s, n_show):
    """RptSeq going backwards from one message to the next in this order of the messages."""
    if len(s) < 2:
        return
    prev, cur = s[:-1], s[1:]
    back = cur[:, 1] < prev[:, 1]
    idx = np.flatnonzero(back)
    u, c = np.unique(prev[idx, 6] * 10 + cur[idx, 6], return_counts=True)
    desc = ", ".join(f"{KIND[int(a)]}->{KIND[int(b)]}: {int(n):,}" for a, b, n in zip(u // 10, u % 10, c))
    print(f"  {name}: RptSeq goes backwards from one message to the next {len(idx):,} times" + (f" ({desc})" if desc else ""))
    for i in idx[:n_show]:
        a, b = s[i], s[i + 1]
        print(f"      {KIND[int(a[6])]} ts={a[0]} seq={a[3]} sent={a[4]} rpt={a[1]}  ->  "
              f"{KIND[int(b[6])]} ts={b[0]} seq={b[3]} sent={b[4]} rpt={b[1]}   (capture dt={b[0] - a[0]:,} ns, packet step={b[3] - a[3]})")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--entries", required=True)
    ap.add_argument("--root", required=True, help="pcap root; only used to list the files of the date")
    ap.add_argument("--dates", required=True)
    ap.add_argument("--contracts", nargs="+", required=True, help="SYMBOL:SECURITYID")
    ap.add_argument("--examples", type=int, default=6, help="how many backwards steps to print")
    a = ap.parse_args(argv)

    dates = _dates(a.dates)
    files, n_warm, n_missing = trading_day_files(a.root, a.entries, dates)
    print(f"[rptseq_check] {dates[0]}..{dates[-1]}: {len(files)} entry files ({n_warm} warm-up), {n_missing} missing", flush=True)
    ents = load_entries(files)
    gaps_all = ents["gap"]
    n_gaps_all = int(gaps_all[:, G["missing"]].sum()) if len(gaps_all) else 0
    for spec in a.contracts:
        symbol, sid = spec.split(":")
        e = only_sid(ents, int(sid))
        bm, tm = _cols(e["book"], 2), _cols(e["trade"], 3)
        if not len(bm):
            print(f"\n== {symbol} (sid {sid}) == no book messages")
            continue
        port = int(e["book"][0, B["port"]])
        gp = gaps_all[gaps_all[:, G["port"]] == port] if len(gaps_all) else gaps_all
        gts = np.sort(gp[:, 0]) if len(gp) else np.zeros(0, np.int64)
        cap, by_ts = _orders(bm, tm)
        t0, t1 = by_ts[0, 0], by_ts[-1, 0]
        inside = gts[(gts > t0) & (gts <= t1)]
        hours = (t1 - t0) / 3600e9
        # a gap row is handled before the messages of the packet it belongs to: the contract's next message
        # is the first one at or after the gap time
        k = np.searchsorted(by_ts[:, 0], inside, side="left")
        k = k[k >= 1]
        not_ours = int((((by_ts[k, 1] - by_ts[k - 1, 1]) & U32) == 1).sum())
        print(f"\n== {symbol} (sid {sid}), port {port} ==  book messages {len(bm):,} in {int(bm[:, 2].max() - bm[:, 2].min()) + 1} files | "
              f"trade messages {len(tm):,} | span {hours:.1f} h", flush=True)
        print(f"channel gaps on port {port} between the contract's first and last message: {len(inside):,} rows, "
              f"{int(gp[np.isin(gp[:, 0], inside), G['missing']].sum()) if len(inside) else 0:,} packets; "
              f"on all ports: {len(gaps_all):,} rows, {n_gaps_all:,} packets")
        print(f"  the contract's next message continued its RptSeq (not its loss): {not_ours:,} | "
              f"did not (may be its loss): {len(inside) - not_ours:,}")
        print("capture timestamps (pcap) inside each stream, capture order:")
        for name, s in (("book", bm), ("trade", tm)):
            if len(s) > 1:
                back = s[:-1, 0] - s[1:, 0]
                inv = back > 0
                print(f"  {name}: backwards from one message to the next {int(inv.sum()):,} of {len(s) - 1:,} "
                      f"(more than 1 us: {int((inv & (back > 10 ** 3)).sum()):,}; more than 1 ms: {int((inv & (back > 10 ** 6)).sum()):,}; "
                      f"largest {max(int(back.max()), 0):,} ns)")
        print("message order:")
        _backwards("book + trade in capture order (file, msg_id) - the order BookReplay uses", cap, 0)
        _backwards("book + trade sorted by capture timestamp, book before trade (the order until 2026-12-06)", by_ts, a.examples)
        print("RptSeq between consecutive messages, book only (capture order):\n" + _report(bm, gts, tm[:, 1]))
        if len(tm):
            print("RptSeq between consecutive messages, book + trade in capture order:\n" + _report(cap, gts))
            print("RptSeq between consecutive messages, book + trade sorted by timestamp:\n" + _report(by_ts, gts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
