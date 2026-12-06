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
  * jumps across a file boundary, where the per-file channel tracking cannot see a gap.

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


def _messages(rows):
    """One row per message (the rows of one message share their msg_id)."""
    if not len(rows):
        return rows
    mid = rows[:, 1]
    return rows[np.r_[True, mid[1:] != mid[:-1]]]


def _stream(book, trade):
    """(ts, rpt, file index) of the book messages, of the trade messages, and of both in capture order."""
    m, tr = _messages(book), _messages(trade)
    bm = np.c_[m[:, 0], m[:, B["rpt_seq"]], m[:, 1] >> 32]
    tm = np.c_[tr[:, 0], tr[:, T["rpt_seq"]], tr[:, 1] >> 32] if len(tr) else np.zeros((0, 3), np.int64)
    both = np.r_[bm, tm]
    return bm, tm, both[np.argsort(both[:, 0], kind="stable")]


def _report(s, gts, trade_rpt=None):
    """Counts for one stream of messages in capture order: columns ts, rpt, file index."""
    ts, rpt, fidx = s[:, 0], s[:, 1], s[:, 2]
    prev, cur = rpt[:-1], rpt[1:]
    d = (cur - prev) & U32
    wrap = (prev > 0xFFFF0000) & (cur < 0x10000)
    step1 = ~wrap & (d == 1)
    repeated = int((~wrap & (cur <= prev)).sum())
    jump = ~wrap & (d > 1)
    skipped = d[jump] - 1
    in_gap = np.searchsorted(gts, ts[1:], side="right") - np.searchsorted(gts, ts[:-1], side="right")
    boundary = fidx[1:] != fidx[:-1]
    n = max(1, len(prev))
    hist = "  ".join(
        (f"{lo}" if lo == hi else f"{lo}-{hi}" if hi < 1 << 32 else f">{lo - 1}") + f": {int(((skipped >= lo) & (skipped <= hi)).sum()):,}"
        for lo, hi in BINS)
    out = [f"  +1: {int(step1.sum()):,} ({100.0 * step1.sum() / n:.2f}%) | repeated or out of order: {repeated:,} | "
           f"jumps: {int(jump.sum()):,} ({100.0 * jump.sum() / n:.2f}%), {int(skipped.sum()):,} numbers skipped",
           f"    numbers skipped per jump:  {hist}",
           f"    jumps with a channel gap between the two messages: {int((jump & (in_gap > 0)).sum()):,} (only these can be "
           f"loss) | without a gap: {int((jump & (in_gap == 0)).sum()):,}",
           f"    jumps across a file boundary: {int((jump & boundary).sum()):,} of {int(boundary.sum()):,} boundaries"]
    if trade_rpt is not None and len(trade_rpt) and jump.any():
        tr = np.sort(trade_rpt)
        n_tr = np.searchsorted(tr, cur, side="left") - np.searchsorted(tr, prev, side="right")
        out.append(f"    of the skipped numbers, {int(n_tr[jump].sum()):,} are trade messages of the contract (kept in the entries)")
    return "\n".join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--entries", required=True)
    ap.add_argument("--root", required=True, help="pcap root; only used to list the files of the date")
    ap.add_argument("--dates", required=True)
    ap.add_argument("--contracts", nargs="+", required=True, help="SYMBOL:SECURITYID")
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
        bm, tm, both = _stream(e["book"], e["trade"])
        if not len(bm):
            print(f"\n== {symbol} (sid {sid}) == no book messages")
            continue
        port = int(e["book"][0, B["port"]])
        gp = gaps_all[gaps_all[:, G["port"]] == port] if len(gaps_all) else gaps_all
        gts = np.sort(gp[:, 0]) if len(gp) else np.zeros(0, np.int64)
        t0, t1 = both[0, 0], both[-1, 0]
        inside = gts[(gts > t0) & (gts <= t1)]
        hours = (t1 - t0) / 3600e9
        # a gap row is handled before the messages of the packet it belongs to: the contract's next message
        # is the first one at or after the gap time
        k = np.searchsorted(both[:, 0], inside, side="left")
        k = k[k >= 1]
        d_next = (both[k, 1] - both[k - 1, 1]) & U32
        not_ours = int((d_next == 1).sum())
        n_files = int(both[:, 2].max() - both[:, 2].min()) + 1
        print(f"\n== {symbol} (sid {sid}), port {port} ==  book messages {len(bm):,} in {n_files} files | "
              f"trade messages {len(tm):,} | span {hours:.1f} h", flush=True)
        print(f"channel gaps on port {port} between the contract's first and last message: {len(inside):,} rows, "
              f"{int(gp[np.isin(gp[:, 0], inside), G['missing']].sum()) if len(inside) else 0:,} packets "
              f"({len(inside) / max(hours, 1e-9):.1f} rows/h); on all ports: {len(gaps_all):,} rows, {n_gaps_all:,} packets")
        print(f"  the contract's next message continued its RptSeq (not its loss): {not_ours:,} | "
              f"did not (may be its loss): {len(inside) - not_ours:,}")
        print("RptSeq between consecutive book messages:\n" + _report(bm, gts, tm[:, 1]))
        if len(tm):
            print("RptSeq between consecutive book and trade messages together:\n" + _report(both, gts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
