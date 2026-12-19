#!/usr/bin/env python3
"""Test of build/mdp3q on a hand-built order book (expected values worked out by hand in the comments).

Run: python3 tests/test_mdp3q.py   (needs build/mdp3q and build/mdp3x)
"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
Q = os.path.join(ROOT, "build", "mdp3q")
T0 = 1738540800                      # 2025-02-03 00:00 UTC
NS = 10**9
SID, PORT = 5002, 14310
NULL64 = 2**63 - 1
FAILS = []


def ns(t):
    return T0 * NS + int(round(t * NS))


def px(v):
    return int(round(v * NS))


def check(name, got, want):
    ok = got == want
    print(("ok   " if ok else "FAIL ") + f"{name}: got {got!r} want {want!r}")
    if not ok:
        FAILS.append(name)


class Feed:
    def __init__(self):
        self.book, self.trade, self.mbo, self.seq, self.rs = [], [], [], 0, 0

    def pkt(self, t):
        self.seq += 1
        self.t = t
        return self

    def b(self, level, action, etype, price, qty, norders):
        self.rs += 1
        self.book.append(struct.pack("<QQqIiIiiHBBcB6x", ns(self.t), ns(self.t), px(price), self.seq, SID, self.rs, qty,
                                     norders, PORT, level, action, etype.encode(), 0))

    def tr(self, price, qty, aggr):
        self.rs += 1
        self.trade.append(struct.pack("<QQqIiIiiIHBBB3x", ns(self.t), ns(self.t), px(price), self.seq, SID, self.rs, qty,
                                      2, 7, PORT, aggr, 0, 0))

    def o(self, src, action, oid, side, price, qty, prio):
        self.mbo.append(struct.pack("<QQqIiIiQQHBBcBBB", ns(self.t), ns(self.t), px(price) if price is not None else NULL64,
                                    self.seq, SID, 0, qty, oid, prio if prio is not None else 2**64 - 1, PORT, src, action,
                                    side.encode() if side else b"\0", 0, 0, 0))


def build(root):
    f = Feed()
    A, B, C, D, E, F_, G, I, K = 1, 2, 3, 4, 5, 6, 7, 9, 11
    f.pkt(1.0)
    f.b(1, 0, "0", 100.00, 5, 2); f.b(2, 0, "0", 99.75, 5, 1); f.b(1, 0, "1", 100.25, 4, 1); f.b(2, 0, "1", 100.50, 3, 1)
    f.o(46, 0, K, "1", 100.50, 3, 8); f.o(46, 0, E, "0", 99.75, 5, 9); f.o(46, 0, A, "0", 100.00, 2, 10)
    f.o(46, 0, B, "0", 100.00, 3, 11); f.o(46, 0, C, "1", 100.25, 4, 12)
    f.pkt(3.0)
    f.b(1, 1, "0", 100.00, 6, 3); f.o(46, 0, D, "0", 100.00, 1, 13)
    f.pkt(4.0)
    f.b(1, 1, "0", 100.00, 4, 2); f.o(46, 2, A, "0", 100.00, 2, None)
    f.pkt(5.0)
    f.tr(100.00, 3, 2); f.o(48, 0, B, None, 100.00, 3, 0); f.o(48, 0, 999, None, 100.00, 3, 0)
    f.b(1, 1, "0", 100.00, 1, 1); f.o(46, 2, B, "0", 100.00, 0, None)
    f.pkt(6.0)
    f.tr(100.00, 1, 2); f.o(48, 0, D, None, 100.00, 1, 0); f.o(48, 0, 998, None, 100.00, 1, 0)
    f.b(1, 2, "0", 100.00, 0, 0); f.o(46, 2, D, "0", 100.00, 0, None)
    f.pkt(7.0)
    f.b(1, 0, "1", 100.00, 1, 1); f.o(46, 0, F_, "1", 100.00, 1, 14)
    f.pkt(7.5)
    f.b(1, 1, "0", 99.75, 7, 2); f.o(46, 0, G, "0", 99.75, 2, 15)
    f.pkt(8.0)
    f.tr(99.75, 2, 2); f.o(48, 0, G, None, 99.75, 2, 0); f.o(48, 0, 997, None, 99.75, 2, 0)
    f.b(1, 1, "0", 99.75, 5, 1); f.o(46, 2, G, "0", 99.75, 0, None)
    f.pkt(9.0)
    f.tr(100.00, 1, 1); f.o(48, 0, F_, None, 100.00, 1, 0); f.o(48, 0, 996, None, 100.00, 1, 0)
    f.b(1, 1, "1", 100.00, 1, 1); f.o(46, 1, F_, "1", 100.00, 1, 16)
    f.pkt(10.0)
    f.b(2, 0, "0", 99.50, 1, 1); f.o(46, 0, I, "0", 99.50, 1, 5)
    f.pkt(30.0)
    f.b(2, 1, "1", 100.25, 4, 1)
    d = os.path.join(root, "x", "20250203")
    os.makedirs(d)
    pre = os.path.join(d, "000000")
    open(pre + ".book.bin", "wb").write(b"".join(f.book))
    open(pre + ".trade.bin", "wb").write(b"".join(f.trade))
    open(pre + ".mbo.bin", "wb").write(b"".join(f.mbo))
    open(pre + ".evt.tsv", "w").write("")
    open(os.path.join(root, "cfg.txt"), "w").write(f"{SID} ES ESH5 25 0.01\n")
    open(os.path.join(root, "front.tsv"), "w").write("product\tsession_date\tsid\tcontract\tvolume\tthin\n"
                                                     f"ES\t2025-02-03\t{SID}\tESH5\t1\t0\n")
    open(os.path.join(root, "req.txt"), "w").write(f"1 ES {ns(2.0)} 1\n2 ES {ns(2.5)} -1\n")


def build_aggr(root):
    """Second scenario: resting orders amended to cross the spread are filled as aggressors. Their fills arrive
    before their book update (the order still sits at its old price), so they must not fill the phantom, enter
    the FIFO check or look like iceberg refills. A fill whose book price is outside the traded prices is stale."""
    f = Feed()
    A, B, C, D, H, J, L, M = 21, 22, 23, 24, 25, 26, 27, 28
    f.pkt(1.0)
    f.b(1, 0, "0", 100.00, 3, 2); f.b(2, 0, "0", 99.75, 1, 1); f.b(3, 0, "0", 99.50, 2, 1)
    f.b(1, 0, "1", 100.25, 4, 1); f.b(2, 0, "1", 100.50, 5, 1)
    f.o(46, 0, M, "0", 99.50, 2, 7); f.o(46, 0, D, "1", 100.50, 5, 8); f.o(46, 0, J, "0", 99.75, 1, 9)
    f.o(46, 0, A, "0", 100.00, 1, 10); f.o(46, 0, B, "0", 100.00, 2, 11); f.o(46, 0, C, "1", 100.25, 4, 12)
    # phantom (req 1, buy) decided at 2.0, joins 100.00 at 2.005 behind A and B (queue ahead 3), priority 12
    f.pkt(3.0)
    f.b(1, 1, "0", 100.00, 5, 3); f.o(46, 0, H, "0", 100.00, 2, 13)
    f.pkt(3.5)
    f.b(1, 1, "0", 100.00, 6, 4); f.o(46, 0, L, "0", 100.00, 1, 14)
    f.pkt(4.0)   # H (behind the phantom) amended to buy 2 at 100.25, crosses C: H is the buy aggressor
    f.tr(100.25, 2, 1); f.o(48, 0, H, None, 100.25, 2, 0); f.o(48, 0, C, None, 100.25, 2, 0)
    f.b(1, 1, "1", 100.25, 2, 1); f.b(1, 1, "0", 100.00, 4, 3)
    f.o(46, 1, C, "1", 100.25, 2, 12); f.o(46, 2, H, "0", 100.00, 0, None)
    f.pkt(5.0)   # no aggressor side; L's book price 100.00 is outside the traded price 100.25: stale, L stays
    f.tr(100.25, 1, 0); f.o(48, 0, C, None, 100.25, 1, 0); f.o(48, 0, L, None, 100.25, 1, 0)
    f.b(1, 1, "1", 100.25, 1, 1); f.o(46, 1, C, "1", 100.25, 1, 12)
    f.pkt(6.0)   # J (bid 99.75, worse than the phantom) amended to buy 2 at 100.25: fills 1, rests 1 at 100.25
    f.tr(100.25, 1, 1); f.o(48, 0, J, None, 100.25, 1, 0); f.o(48, 0, C, None, 100.25, 1, 0)
    f.b(1, 2, "1", 100.25, 0, 0); f.b(2, 2, "0", 99.75, 0, 0); f.b(1, 0, "0", 100.25, 1, 1)
    f.o(46, 2, C, "1", 100.25, 0, None); f.o(46, 1, J, "0", 100.25, 1, 20)
    f.pkt(7.0)   # sell aggressor hits J at 100.25 and A, B at 100.00 (passive, all ahead of the phantom)
    f.tr(100.25, 1, 2); f.tr(100.00, 3, 2)
    f.o(48, 0, J, None, None, 1, 0); f.o(48, 0, A, None, None, 1, 0); f.o(48, 0, B, None, None, 2, 0)
    f.o(48, 0, 999, None, None, 4, 0)
    f.b(1, 2, "0", 100.25, 0, 0); f.b(1, 1, "0", 100.00, 1, 1)
    f.o(46, 2, J, "0", 100.25, 0, None); f.o(46, 2, A, "0", 100.00, 0, None); f.o(46, 2, B, "0", 100.00, 0, None)
    f.pkt(8.0)   # L (priority 14, behind the phantom) filled passively: the MBO model fills the phantom here
    f.tr(100.00, 1, 2); f.o(48, 0, L, None, 100.00, 1, 0); f.o(48, 0, 998, None, 100.00, 1, 0)
    f.b(1, 2, "0", 100.00, 0, 0); f.o(46, 2, L, "0", 100.00, 0, None)
    f.pkt(9.0)   # D (ask 100.50) filled 2 passively, then moved to 100.75 with 4 in the same event: not an iceberg
    f.tr(100.50, 2, 1); f.o(48, 0, D, None, 100.50, 2, 0); f.o(48, 0, 997, None, 100.50, 2, 0)
    f.b(1, 2, "1", 100.50, 0, 0); f.b(1, 0, "1", 100.75, 4, 1); f.o(46, 1, D, "1", 100.75, 4, 21)
    f.pkt(30.0)
    f.b(1, 1, "1", 100.75, 4, 1)
    d = os.path.join(root, "x", "20250203")
    os.makedirs(d)
    pre = os.path.join(d, "000000")
    open(pre + ".book.bin", "wb").write(b"".join(f.book))
    open(pre + ".trade.bin", "wb").write(b"".join(f.trade))
    open(pre + ".mbo.bin", "wb").write(b"".join(f.mbo))
    open(pre + ".evt.tsv", "w").write("")
    open(os.path.join(root, "cfg.txt"), "w").write(f"{SID} ES ESH5 25 0.01\n")
    open(os.path.join(root, "front.tsv"), "w").write("product\tsession_date\tsid\tcontract\tvolume\tthin\n"
                                                     f"ES\t2025-02-03\t{SID}\tESH5\t1\t0\n")
    open(os.path.join(root, "req.txt"), "w").write(f"1 ES {ns(2.0)} 1\n")


def run_q(root):
    x = os.path.join(root, "x")
    out = os.path.join(root, "out")
    p = subprocess.run([Q, "--sids", os.path.join(root, "cfg.txt"), "--front", os.path.join(root, "front.tsv"),
                        "--date", "20250203", "--book-dir", x, "--mbo-dir", x, "--out", out, "--grid-s", "86400",
                        "--lat-ms", "5", "--tmax-s", "20", "--req", os.path.join(root, "req.txt"), "20250203/000000"],
                       capture_output=True, text=True)
    print(p.stderr.strip())
    if p.returncode:
        sys.exit("mdp3q failed")
    return out


def aggr_case():
    root = tempfile.mkdtemp(prefix="mdp3q_aggr_")
    try:
        build_aggr(root)
        out = run_q(root)
        p1 = next(r for r in read(out + ".ph.tsv") if r["req"] == "1")
        for k, v in {"state": "1", "px": str(px(100)), "mbp_q0": "3", "known_q0": "3", "mbo_filled": "1",
                     "mbo_dt": str(ns(8.0) - ns(2.005)), "mbo_reason": "1", "l2c_filled": "1",
                     "l2c_dt": str(ns(8.0) - ns(2.005))}.items():
            check(f"aggr phantom {k}", p1[k], v)
        q = read(out + ".q.tsv")[0]
        for k, v in {"n48": "14", "fills_known": "11", "fills_unknown": "3", "fills_aggr": "2", "fills_stale": "1",
                     "fills_notrade": "0", "pass_vol": "11", "fifo_levels": "7", "fifo_viol": "0", "fifo_viol_qty": "0",
                     "ice_orders": "0"}.items():
            check(f"aggr q {k}", q[k], v)
        check("aggr iceberg rows", len(read(out + ".ice.tsv")), 0)
    finally:
        shutil.rmtree(root)


def read(path):
    rows = [l.rstrip("\n").split("\t") for l in open(path)]
    return [dict(zip(rows[0], r)) for r in rows[1:]]


def main():
    if not os.path.exists(Q):
        sys.exit("missing build/mdp3q: run scripts/build.sh")
    root = tempfile.mkdtemp(prefix="mdp3q_test_")
    try:
        build(root)
        x = os.path.join(root, "x")
        out = os.path.join(root, "out")
        p = subprocess.run([Q, "--sids", os.path.join(root, "cfg.txt"), "--front", os.path.join(root, "front.tsv"),
                            "--date", "20250203", "--book-dir", x, "--mbo-dir", x, "--out", out, "--grid-s", "86400",
                            "--lat-ms", "5", "--tmax-s", "20", "--req", os.path.join(root, "req.txt"), "20250203/000000"],
                           capture_output=True, text=True)
        print(p.stderr.strip())
        if p.returncode:
            sys.exit("mdp3q failed")
        ph = read(out + ".ph.tsv")
        check("phantom rows", len(ph), 4)
        grid = [r for r in ph if r["req"] == "-1"]
        check("grid phantoms at 00:00 rejected (no book yet)", [r["state"] for r in grid], ["0", "0"])
        p1 = next(r for r in ph if r["req"] == "1")
        p2 = next(r for r in ph if r["req"] == "2")
        M = lambda b, a: str(px(b) + px(a))  # noqa: E731
        want1 = {"state": "1", "side": "1", "dec_bid": str(px(100)), "dec_ask": str(px(100.25)), "dec_bq": "5", "dec_aq": "4",
                 "px": str(px(100)), "mbp_q0": "5", "mbp_n0": "2", "known_q0": "5", "known_n0": "2",
                 "mid2_arr": M(100, 100.25),
                 # MBO: order D (priority 13, behind the phantom's 12) filled at 6.0
                 "mbo_filled": "1", "mbo_dt": str(ns(6.0) - ns(2.005)), "mbo_reason": "1", "mbo_mid2": M(100, 100.25),
                 "mbo_mid2_100": M(99.75, 100.25), "mbo_mid2_1000": M(99.75, 100.00), "mbo_mid2_5000": M(99.75, 100.00),
                 "mbo_mid2_30000": M(99.75, 100.00), "mbo_mid2_60000": M(99.75, 100.00),
                 "mbo_jump": "0", "mbo_ahead_at_fill": "0",
                 # L2c: queue 5 -> 4 (level shrank) -> 1 (trade 3) -> 0 (trade 1, not exceeding); filled by the cross at 7.0
                 "l2c_filled": "1", "l2c_dt": str(ns(7.0) - ns(2.005)), "l2c_reason": "3", "l2c_mid2": M(99.75, 100.00),
                 "l2c_mid2_1000": M(99.75, 100.00),
                 # L2p: 5 -> 5 - 2*5/6 -> -3 -> -1 < 0 at 6.0
                 "l2p_filled": "1", "l2p_dt": str(ns(6.0) - ns(2.005)), "l2p_reason": "1", "l2p_mid2": M(100, 100.25),
                 "bid_1s": str(px(100)), "ask_1s": str(px(100.25)), "bid_5s": str(px(99.75)), "ask_5s": str(px(100.00)),
                 "bid_300s": str(px(99.75)), "ask_300s": str(px(100.00))}
        for k, v in want1.items():
            check(f"phantom 1 {k}", p1[k], v)
        want2 = {"state": "1", "side": "-1", "px": str(px(100.25)), "mbp_q0": "4", "known_q0": "4", "mbo_filled": "0",
                 "mbo_dt": "-1", "l2c_filled": "0", "l2p_filled": "0", "bid_1s": str(px(100)), "ask_1s": str(px(100.25)),
                 "bid_5s": str(px(99.75)), "ask_5s": str(px(100.00))}
        for k, v in want2.items():
            check(f"phantom 2 {k}", p2[k], v)
        q = read(out + ".q.tsv")[0]
        wantq = {"n46": "14", "n47": "0", "n48": "8", "new": "9", "upd": "1", "del": "4", "unknown_upd": "0",
                 "unknown_del": "0", "fills_known": "4", "fills_unknown": "4", "fifo_levels": "4", "fifo_viol": "1",
                 "fifo_viol_qty": "5", "nonmono_new": "1", "ice_orders": "1", "ice_vol": "1", "pass_vol": "7",
                 "collisions": "0", "live_end": "5", "fills_aggr": "0", "fills_stale": "0", "fills_notrade": "0"}
        for k, v in wantq.items():
            check(f"q {k}", q[k], v)
        ice = read(out + ".ice.tsv")
        check("iceberg rows", len(ice), 1)
        if ice:
            c = ice[0]
            for k, v in {"ts": str(ns(9.0)), "side": "-1", "px": str(px(100)), "display": "1", "filled_before": "1",
                         "mid2_0": M(99.75, 100.00), "mid2_1s": M(99.75, 100.00), "mid2_60s": M(99.75, 100.00)}.items():
                check(f"iceberg {k}", c[k], v)
    finally:
        shutil.rmtree(root)
    aggr_case()
    if FAILS:
        print(f"\n{len(FAILS)} checks failed")
        sys.exit(1)
    print("\nall checks passed")


if __name__ == "__main__":
    main()
