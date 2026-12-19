#!/usr/bin/env python3
"""Check extracted market-by-order (MBO) records against the market-by-price (MBP) book.

Replays the MBO records (mdp3x extract --mbo) into an order book per SecurityID and, at the end of
every packet that carries MBP entries for a checked SID, compares each outright MBP level the packet
sets (New/Change/Overlay: aggregate quantity and NumberOfOrders) with the sum of the live orders at
that side and price. A Delete is checked against an empty price. Agreement here means the order
entries were decoded and attached to the right instrument, side and price.

Orders resting from before the first file are unknown until they are updated or deleted, so give
warm-up files (--warm N: the first N prefixes build state but are not scored).

Usage: python3 tools/mbo_check.py [--warm N] [--mdp3x PATH] [--book-dir D --mbo-dir D] --sids SID[,SID...] PREFIX...
  PREFIX = extract output prefix (.../YYYYMMDD/HHMMSS), with .book.{bin,pk.zst} and .mbo.{bin,pk.zst};
           with --book-dir/--mbo-dir, PREFIX is YYYYMMDD/HHMMSS under each of those directories
Prints one TSV row per checked SID on stdout, MBO record counts per SID for all SIDs on stderr.
"""
import argparse
import os
import struct
import subprocess
import sys
from collections import Counter, defaultdict

BOOK = struct.Struct("<QQqIiIiiHBBcB6x")
MBO = struct.Struct("<QQqIiIiQQHBBcBBB")
INT32_NULL = 2**31 - 1
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def records(prefix, kind, rec, mdp3x):
    if os.path.exists(f"{prefix}.{kind}.bin"):
        data = open(f"{prefix}.{kind}.bin", "rb").read()
    elif os.path.exists(f"{prefix}.{kind}.pk.zst"):
        p = subprocess.run(f"zstd -dc '{prefix}.{kind}.pk.zst' | '{mdp3x}' unpack", shell=True,
                           capture_output=True, check=True)
        data = p.stdout
    else:
        return iter(())
    return rec.iter_unpack(data)


def batches(it, want, count=None):
    """Group consecutive records of the wanted SIDs by packet key (ts, port, msgseq)."""
    key, cur = None, []
    for r in it:
        if count is not None:
            count[r[4]] += 1
        if r[4] not in want:
            continue
        k = (r[0], r[9] if len(r) == 16 else r[8], r[3])
        if k != key:
            if cur:
                yield key, cur
            key, cur = k, []
        cur.append(r)
    if cur:
        yield key, cur


class Book:
    def __init__(self):
        self.orders = {}                          # oid -> [side, px, qty, inferred]
        self.agg = defaultdict(lambda: [0, 0])    # (side, px) -> [qty, count]
        self.s = Counter()

    def _add(self, side, px, qty, sign):
        a = self.agg[(side, px)]
        a[0] += sign * qty
        a[1] += sign
        if a[1] == 0 and a[0] == 0:
            del self.agg[(side, px)]

    def apply(self, r):
        s = self.s
        src, act, oid = r[10], r[11], r[7]
        s[f"n{src}"] += 1
        if src == 48:
            s["fills"] += 1
            s["fills_known"] += oid in self.orders
            return
        side, px = r[12], r[2]
        qty = 0 if r[6] == INT32_NULL else r[6]
        o = self.orders.get(oid)
        if act == 2:
            s["del"] += 1
            if o is None:
                s["unknown_del"] += 1
                return
            self._add(o[0], o[1], o[2], -1)
            del self.orders[oid]
            return
        if act == 0:
            s["new"] += 1
            if o is not None:
                s["dup_new"] += 1
        elif act == 1:
            s["upd"] += 1
            if o is None:
                s["unknown_upd"] += 1
        else:
            s["bad_action"] += 1
            return
        if o is not None:
            self._add(o[0], o[1], o[2], -1)
            o[0], o[1], o[2] = side, px, qty
        else:
            o = self.orders[oid] = [side, px, qty, act != 0]
        self._add(side, px, qty, 1)

    def reset(self):
        self.orders.clear()
        self.agg.clear()
        self.s["book_reset"] += 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sids", required=True)
    ap.add_argument("--warm", type=int, default=0)
    ap.add_argument("--mdp3x", default=os.path.join(ROOT, "build", "mdp3x"))
    ap.add_argument("--show", type=int, default=5, help="print the first N mismatches per SID")
    ap.add_argument("--book-dir", default="")
    ap.add_argument("--mbo-dir", default="")
    ap.add_argument("prefixes", nargs="+")
    a = ap.parse_args()
    want = {int(x) for x in a.sids.split(",")}
    books = {sid: Book() for sid in want}
    shown = Counter()
    counts = Counter()

    def apply_batch(recs):
        for r in recs:
            books[r[4]].apply(r)

    for i, pre in enumerate(a.prefixes):
        scored = i >= a.warm
        B = batches(records(os.path.join(a.book_dir, pre), "book", BOOK, a.mdp3x), want)
        M = batches(records(os.path.join(a.mbo_dir, pre), "mbo", MBO, a.mdp3x), want, counts)
        mb = next(M, None)
        for bkey, brecs in B:
            while mb is not None and mb[0] <= bkey:
                apply_batch(mb[1])
                mb = next(M, None)
            last = {}
            for r in brecs:
                sid, etype, action = r[4], r[11], r[10]
                if etype == b"J":
                    books[sid].reset()
                    last = {k: v for k, v in last.items() if k[0] != sid}
                    continue
                if etype not in (b"0", b"1") or action in (3, 4):
                    continue
                last[(sid, etype, r[2])] = r
            if not scored:
                continue
            for (sid, side, px), r in last.items():
                bk = books[sid]
                q, n = bk.agg.get((side, px), (0, 0))
                s = bk.s
                if r[10] == 2:
                    s["del_cmp"] += 1
                    s["del_ok"] += n == 0
                    continue
                ok_q, ok_n = q == r[6], n == r[7]
                s["cmp"] += 1
                s["cmp_ok"] += ok_q and ok_n
                s["qty_bad"] += not ok_q
                s["cnt_bad"] += not ok_n
                if r[9] == 1:
                    s["l1_cmp"] += 1
                    s["l1_ok"] += ok_q and ok_n
                if not (ok_q and ok_n):
                    inferred = any(o[3] for o in bk.orders.values() if o[0] == side and o[1] == px)
                    s["bad_with_inferred"] += inferred
                    s["bad_fewer_orders"] += n < r[7]
                    if shown[sid] < a.show:
                        shown[sid] += 1
                        print(f"mismatch sid={sid} {pre} ts={r[0]} side={side.decode()} px={px} lvl={r[9]} "
                              f"act={r[10]} mbp=({r[6]},{r[7]}) mbo=({q},{n}) inferred={inferred}", file=sys.stderr)
        while mb is not None:
            apply_batch(mb[1])
            mb = next(M, None)

    cols = ["n46", "n47", "n48", "new", "upd", "del", "dup_new", "unknown_upd", "unknown_del", "bad_action",
            "book_reset", "cmp", "cmp_ok", "qty_bad", "cnt_bad", "bad_fewer_orders", "bad_with_inferred",
            "l1_cmp", "l1_ok", "del_cmp", "del_ok", "fills", "fills_known"]
    print("sid\t" + "\t".join(cols) + "\tlive_end\tinferred_end\tcmp_ok_rate\tl1_ok_rate")
    for sid in sorted(want):
        s, bk = books[sid].s, books[sid]
        rate = s["cmp_ok"] / s["cmp"] if s["cmp"] else float("nan")
        l1 = s["l1_ok"] / s["l1_cmp"] if s["l1_cmp"] else float("nan")
        print(f"{sid}\t" + "\t".join(str(s[c]) for c in cols)
              + f"\t{len(bk.orders)}\t{sum(o[3] for o in bk.orders.values())}\t{rate:.6f}\t{l1:.6f}")
    for sid, n in counts.most_common():
        print(f"mbo_records\t{sid}\t{n}", file=sys.stderr)


if __name__ == "__main__":
    main()
