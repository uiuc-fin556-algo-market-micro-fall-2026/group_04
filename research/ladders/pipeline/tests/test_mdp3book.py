#!/usr/bin/env python3
"""Tests of build/mdp3book on synthetic extract files.

Book records are written with the struct layouts of records.h; expected metrics come from a small
L1 reference model below (piecewise-constant quotes), not from the C code.

Run: python3 tests/test_mdp3book.py   (needs build/mdp3book and build/mdp3x; zstd for one case)
"""
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOOK = os.path.join(ROOT, "build", "mdp3book")
MDP3X = os.path.join(ROOT, "build", "mdp3x")
T0 = 1738540800            # 2025-02-03 00:00:00 UTC
NS = 10**9
PORT = 14310
SID = 5002
INT64_NULL = 2**63 - 1
FAILS = []


def ns(t):
    return T0 * NS + int(round(t * NS))


def px(v):
    return int(round(v * NS))


def check(name, got, want, tol=1e-8):
    if isinstance(want, float) or isinstance(got, float):
        ok = (math.isnan(want) and math.isnan(got)) if (isinstance(want, float) and math.isnan(want)) else \
            abs(got - want) <= tol * max(1.0, abs(want))
    else:
        ok = got == want
    print(("ok   " if ok else "FAIL ") + f"{name}: got {got!r} want {want!r}")
    if not ok:
        FAILS.append(name)


class Ext:
    """One 10-minute extract (records kept in arrival order, as mdp3x writes them)."""

    def __init__(self, root, day, hms):
        self.prefix = os.path.join(root, day, hms)
        os.makedirs(os.path.dirname(self.prefix), exist_ok=True)
        self.book, self.trade, self.evt = [], [], []

    def b(self, t, seq, tx, rs, level, action, etype, price, qty, sid=SID, port=PORT):
        self.book.append(struct.pack("<QQqIiIiiHBBcB6x", ns(t), ns(tx), px(price) if price is not None else INT64_NULL,
                                     seq, sid, rs, qty, 1, port, level, action, etype.encode(), 0))

    def tr(self, t, seq, tx, rs, price, qty, aggr, sid=SID, port=PORT):
        self.trade.append(struct.pack("<QQqIiIiiIHBBB3x", ns(t), ns(tx), px(price), seq, sid, rs, qty, 1, 7, port,
                                      aggr, 0, 0))

    def e(self, line):
        self.evt.append(line)

    def write(self):
        with open(self.prefix + ".book.bin", "wb") as f:
            f.write(b"".join(self.book))
        with open(self.prefix + ".trade.bin", "wb") as f:
            f.write(b"".join(self.trade))
        with open(self.prefix + ".evt.tsv", "w") as f:
            f.write("".join(l + "\n" for l in self.evt))
        return self.prefix


def run(prefixes, root, *opts, sids=(f"{SID} ES",)):
    sids_path = os.path.join(root, "sids.txt")
    with open(sids_path, "w") as f:
        f.write("".join(f"{s}\n" for s in sids))
    out = os.path.join(root, "out")
    p = subprocess.run([BOOK, "--sids", sids_path, "--out", out, "--mdp3x", MDP3X, *opts, *prefixes],
                       capture_output=True, text=True)
    if p.returncode:
        print(p.stderr)
        raise SystemExit("mdp3book failed")
    return out, p.stdout, p.stderr


def read_tsv(path):
    with open(path) as f:
        rows = [l.rstrip("\n").split("\t") for l in f]
    hdr = rows[0]
    out = []
    for r in rows[1:]:
        d = {}
        for k, v in zip(hdr, r):
            try:
                d[k] = int(v)
            except ValueError:
                try:
                    d[k] = float(v)
                except ValueError:
                    d[k] = v
        out.append(d)
    return out


# ---------- L1 reference model ----------
def ref_metrics(timeline, trades, t_end, nb):
    """timeline: [(t, state)] in time order, state = (bid, bq, ask, aq) | 'u' (book unknown) | 'h' (not trading).
    The first entry starts the clock. trades: [(t, price, qty, side)]."""
    B = [dict(trading_s=0.0, valid_s=0.0, unconf_s=0.0, spread=0.0, rspread=0.0, bq1=0.0, aq1=0.0, imb1=0.0,
              mids=[], rv=0.0, n_rv=0, n_l1chg=0, ofi=0, n_trd=0, vol=0, buy=0, sell=0, vwap=0.0, q_es=0.0, es=0.0,
              qh={1: 0.0, 5: 0.0, 60: 0.0}, rs={1: 0.0, 5: 0.0, 60: 0.0}, pi={1: 0.0, 5: 0.0, 60: 0.0})
         for _ in range(nb)]

    def bk(t):
        return int(t // 300)

    def valid(s):
        return isinstance(s, tuple)

    def mid(s):
        return (s[0] + s[2]) / 2

    def integrate(s, a, b):
        while a < b:
            e = min(b, (bk(a) + 1) * 300)
            d = B[bk(a)]
            dt = e - a
            if s != "h":
                d["trading_s"] += dt
            if s == "u":
                d["unconf_s"] += dt
            if valid(s):
                spr = s[2] - s[0]
                d["valid_s"] += dt
                d["spread"] += dt * spr
                d["rspread"] += dt * spr / mid(s) * 1e4
                d["bq1"] += dt * s[1]
                d["aq1"] += dt * s[3]
                d["imb1"] += dt * (s[1] - s[3]) / (s[1] + s[3])
                d["mids"].append(mid(s))
            a = e

    prev = None
    for i, (t, s) in enumerate(timeline):
        if i:
            integrate(prev, timeline[i - 1][0], t)
        key = lambda x: x if valid(x) else None
        if key(s) != key(prev):
            B[bk(t)]["n_l1chg"] += 1
        if valid(s) and valid(prev):
            B[bk(t)]["ofi"] += ((s[1] if s[0] >= prev[0] else 0) - (prev[1] if s[0] <= prev[0] else 0)
                                - (s[3] if s[2] <= prev[2] else 0) + (prev[3] if s[2] >= prev[2] else 0))
        if valid(s):
            B[bk(t)]["mids"].append(mid(s))
        prev = s
    integrate(prev, timeline[-1][0], t_end)

    def state_at(x, strict=False):
        cur = None
        for t, s in timeline:
            if t < x or (t == x and not strict):
                cur = s
        return cur

    last = None
    for sec in range(math.ceil(timeline[0][0]), t_end):
        s = state_at(sec)
        if not valid(s):
            last = None
            continue
        if last is not None:
            B[bk(sec)]["rv"] += math.log(mid(s) / last) ** 2
            B[bk(sec)]["n_rv"] += 1
        last = mid(s)

    for t, p, q, side in trades:
        d = B[bk(t)]
        d["n_trd"] += 1
        d["vol"] += q
        d["buy" if side > 0 else "sell"] += q
        d["vwap"] += p * q
        s0 = state_at(t, strict=True)
        if valid(s0):
            m0 = mid(s0)
            d["q_es"] += q
            d["es"] += q * 2 * side * (p - m0) / m0 * 1e4
            for h in (1, 5, 60):
                if t + h < t_end and valid(state_at(t + h)):
                    m1 = mid(state_at(t + h))
                    d["qh"][h] += q
                    d["rs"][h] += q * 2 * side * (p - m1) / m0 * 1e4
                    d["pi"][h] += q * 2 * side * (m1 - m0) / m0 * 1e4
    return B


def compare_bucket(tag, row, d):
    nan = float("nan")
    div = lambda a, b: a / b if b > 0 else nan
    check(f"{tag} trading_s", row["trading_s"], round(d["trading_s"], 3), 1e-6)
    check(f"{tag} valid_s", row["valid_s"], round(d["valid_s"], 3), 1e-6)
    check(f"{tag} unconf_s", row["unconf_s"], round(d["unconf_s"], 3), 1e-6)
    for k in ("spread", "rspread", "bq1", "aq1", "imb1"):
        col = "rspread_bps" if k == "rspread" else k
        check(f"{tag} {col}", float(row[col]), div(d[k], d["valid_s"]))
    if d["mids"]:
        check(f"{tag} mid_o", float(row["mid_o"]), d["mids"][0])
        check(f"{tag} mid_h", float(row["mid_h"]), max(d["mids"]))
        check(f"{tag} mid_l", float(row["mid_l"]), min(d["mids"]))
        check(f"{tag} mid_c", float(row["mid_c"]), d["mids"][-1])
    check(f"{tag} rv1s", float(row["rv1s"]), d["rv"], 1e-7)
    check(f"{tag} n_rv", row["n_rv"], d["n_rv"])
    check(f"{tag} n_l1chg", row["n_l1chg"], d["n_l1chg"])
    check(f"{tag} ofi1", row["ofi1"], d["ofi"])
    check(f"{tag} n_trd", row["n_trd"], d["n_trd"])
    check(f"{tag} vol", row["vol"], d["vol"])
    check(f"{tag} buy_vol", row["buy_vol"], d["buy"])
    check(f"{tag} sell_vol", row["sell_vol"], d["sell"])
    check(f"{tag} vwap", float(row["vwap"]), div(d["vwap"], d["vol"]))
    check(f"{tag} es_bps", float(row["es_bps"]), div(d["es"], d["q_es"]))
    for h in (1, 5, 60):
        check(f"{tag} q_h{h}", row[f"q_h{h}"], int(d["qh"][h]))
        check(f"{tag} rs{h}_bps", float(row[f"rs{h}_bps"]), div(d["rs"][h], d["qh"][h]))
        check(f"{tag} pi{h}_bps", float(row[f"pi{h}_bps"]), div(d["pi"][h], d["qh"][h]))


# ---------- cases ----------
def case_core(root):
    """Quotes, trades, a gap that hid an update, a gap that did not, trading status, channel reset."""
    a = Ext(root, "20250203", "000000")
    rs = iter(range(1, 1000))
    a.b(1.5, 1, 1.5, next(rs), 1, 0, "0", 100.00, 10)
    a.b(1.5, 1, 1.5, next(rs), 1, 0, "1", 100.50, 5)
    a.b(61.5, 2, 61.5, next(rs), 1, 0, "0", 100.25, 4)
    a.b(121.5, 3, 121.5, next(rs), 1, 1, "0", 100.25, 6)
    a.b(181.5, 4, 181.5, next(rs), 1, 2, "0", 100.25, 0)
    a.tr(241.5, 5, 241.5, next(rs), 100.50, 2, 1)           # same packet and event as the book change below
    a.b(241.5, 5, 241.5, next(rs), 1, 1, "1", 100.50, 3)
    a.b(250.5, 6, 250.5, next(rs), 1, 0, "1", 100.25, 1)
    a.tr(320.5, 7, 320.5, next(rs), 100.00, 1, 2)
    a.b(400.5, 8, 400.5, next(rs), 1, 1, "0", 100.00, 12)
    b = Ext(root, "20250203", "001000")
    b.e(f"G\t{ns(700.5)}\t{PORT}\t20\t22")
    next(rs)                                                  # the gap hid one message for this instrument
    b.b(710.5, 22, 710.5, next(rs), 1, 1, "1", 100.25, 2)
    b.b(770.5, 23, 770.5, next(rs), 1, 1, "0", 100.00, 9)
    b.e(f"G\t{ns(800.5)}\t{PORT}\t24\t30")
    b.b(810.5, 30, 810.5, next(rs), 1, 1, "1", 100.25, 4)    # RptSeq +1: nothing lost for this instrument
    b.e(f"S\t{ns(850.5)}\t{PORT}\t31\t{SID}\t\t\t20123\t21\t0\t0")     # instrument-level: no group
    b.e(f"S\t{ns(870.5)}\t{PORT}\t32\t-1\tNQ\t\t20123\t17\t0\t0")       # another group
    b.e(f"S\t{ns(880.5)}\t{PORT}\t33\t-1\tES\t\t20123\t17\t0\t0")       # group from the sids file
    b.e(f"R\t{ns(950.5)}\t{PORT}\t34\t310\t{ns(950.5)}")
    b.b(1000.5, 35, 1000.5, 1, 1, 0, "0", 99.75, 1)
    b.b(1000.5, 35, 1000.5, 2, 1, 0, "1", 100.00, 1)
    pa, pb = a.write(), b.write()

    timeline = [(1.5, (100.00, 10, 100.50, 5)), (61.5, (100.25, 4, 100.50, 5)), (121.5, (100.25, 6, 100.50, 5)),
                (181.5, (100.00, 10, 100.50, 5)), (241.5, (100.00, 10, 100.50, 3)), (250.5, (100.00, 10, 100.25, 1)),
                (400.5, (100.00, 12, 100.25, 1)), (710.5, "u"), (770.5, (100.00, 9, 100.25, 2)),
                (810.5, (100.00, 9, 100.25, 4)), (850.5, "h"), (880.5, (100.00, 9, 100.25, 4)), (950.5, "u"),
                (1000.5, (99.75, 1, 100.00, 1))]
    trades = [(241.5, 100.50, 2, 1), (320.5, 100.00, 1, -1)]
    ref = ref_metrics(timeline, trades, 1200, 4)
    n_upd = [0] * 4
    for r in a.book + b.book:
        n_upd[(struct.unpack_from("<Q", r)[0] // NS - T0) // 300] += 1

    out, _, err = run([pa, pb], root)
    rows = read_tsv(out + ".bkt.tsv")
    check("core: one row per bucket", [r["t"] for r in rows], [T0 + 300 * k for k in range(4)])
    for k, row in enumerate(rows):
        compare_bucket(f"core b{k}", row, ref[k])
        check(f"core b{k} n_upd", row["n_upd"], n_upd[k])
        check(f"core b{k} d5_s", row["d5_s"], 0.0)
    qc = read_tsv(out + ".qc.tsv")[0]
    for k, v in dict(gap_events=2, gap_hits=1, resets=1, rptseq_back=0, chg_mismatch=0, del_mismatch=0,
                     new_order=0, crossed=0, unresolved=0, group="ES", status=17, book=13, trade=2).items():
        check(f"core qc {k}", qc[k], v)
    check("core summary line", "evt R=1 G=2 B=0 S=3" in err, True)
    return [pa, pb], out


def case_pk(root, prefixes, out_bin):
    """Packed (.pk.zst) input gives byte-identical output."""
    if not shutil.which("zstd"):
        print("skip pk: no zstd")
        return
    for p in prefixes:
        for k in ("book", "trade"):
            subprocess.run(f"'{MDP3X}' pack < '{p}.{k}.bin' | zstd -q -f -o '{p}.{k}.pk.zst'", shell=True, check=True)
            os.rename(f"{p}.{k}.bin", f"{p}.{k}.bin.orig")
    out, _, _ = run(prefixes, root)
    for ext in (".bkt.tsv", ".qc.tsv"):
        with open(out_bin + ext + ".bin") as f1, open(out + ext) as f2:
            check(f"pk input {ext} identical", f2.read() == f1.read(), True)


def case_actions(root):
    """Every MDUpdateAction, checked level by level with --trace."""
    a = Ext(root, "20250203", "000000")
    ops = [  # (level, action, etype, price, qty)
        (1, 0, "0", 100, 1),      # cold start: only level 1 known
        (0, 0, "J", None, 0),     # empty book: every level known (empty)
        (1, 0, "0", 100, 1),
        (1, 0, "0", 101, 2),
        (3, 0, "0", 99, 3),
        (2, 0, "0", 100.5, 4),
        (3, 1, "0", 100, 7),      # change size
        (2, 2, "0", 100.5, 0),    # delete level 2
        (1, 5, "0", 101.5, 9),    # overlay level 1
        (2, 3, "0", None, 0),     # delete thru: levels 1-2
        (1, 0, "0", 102, 1), (2, 0, "0", 101, 1), (3, 0, "0", 100, 1),
        (3, 4, "0", None, 0),     # delete from level 3 down
        (1, 1, "0", 105, 5),      # change at a price we do not hold: mismatch, keep only level 1
    ]
    for i, (lvl, act, et, p, q) in enumerate(ops):
        t = 10 + i
        a.b(t, i + 1, t, i + 1, lvl, act, et, p, q)
    n = len(ops)
    for j in range(11):          # fill the ask side to 10 levels, then push one more in at the top
        t = 100 + j
        a.b(t, n + j + 1, t, n + j + 1, 1 if j == 10 else j + 1, 0, "1", 200 + (j if j < 10 else -1), j + 1)
    out, trace, _ = run([a.write()], root, "--trace", str(SID))
    bid = [l.split("\t") for l in trace.splitlines() if l.split("\t")[2] == "B"]
    E = lambda *lv: " ".join([f"{px(p)}:{q}" for p, q in lv] + ["_"] * (10 - len(lv)))
    want = [
        ("001", E((100, 1))),
        ("3ff", E()),
        ("3ff", E((100, 1))),
        ("3ff", E((101, 2), (100, 1))),
        ("3ff", E((101, 2), (100, 1), (99, 3))),
        ("3ff", E((101, 2), (100.5, 4), (100, 1), (99, 3))),
        ("3ff", E((101, 2), (100.5, 4), (100, 7), (99, 3))),
        ("3ff", E((101, 2), (100, 7), (99, 3))),
        ("3ff", E((101.5, 9), (100, 7), (99, 3))),
        ("3ff", E((99, 3))),
        ("3ff", E((102, 1), (99, 3))),
        ("3ff", E((102, 1), (101, 1), (99, 3))),
        ("3ff", E((102, 1), (101, 1), (100, 1), (99, 3))),
        ("3ff", E((102, 1), (101, 1))),
        ("001", E((105, 5), (101, 1))),
    ]
    check("actions: one trace per event", len(bid), len(ops) + 11)
    for i, (conf, lv) in enumerate(want):
        check(f"actions step {i} conf", bid[i][3], conf)
        check(f"actions step {i} levels", bid[i][4], lv)
    ask = [l.split("\t") for l in trace.splitlines() if l.split("\t")[2] == "A"]
    check("ask full depth, bottom pushed out", ask[-1][4],
          " ".join([f"{px(199)}:11"] + [f"{px(200 + j)}:{j + 1}" for j in range(9)]))
    check("ask conf after pushes", ask[-1][3], "3ff")
    qc = read_tsv(out + ".qc.tsv")[0]
    for k, v in dict(new=19, change=2, delete=1, delete_thru=1, delete_from=1, overlay=1, empty_book=1,
                     chg_mismatch=1, new_order=0, bad_level=0).items():
        check(f"actions qc {k}", qc[k], v)


def case_implied_grid(root):
    """Implied prices join the best bid/offer; grid slots carry quote, OFI and signed volume."""
    a = Ext(root, "20250203", "000000")
    a.b(5.2, 1, 5.2, 1, 1, 0, "0", 100.0, 1)
    a.b(5.2, 1, 5.2, 2, 1, 0, "1", 101.0, 1)
    a.b(5.7, 2, 5.7, 3, 1, 0, "E", 100.5, 7)      # implied bid improves the best bid
    a.b(7.3, 3, 7.3, 4, 1, 0, "F", 101.0, 2)      # implied offer at the outright price adds size
    a.tr(9.1, 4, 9.1, 5, 101.0, 3, 1)
    a.tr(9.6, 5, 9.6, 6, 100.5, 2, 2)
    out, _, _ = run([a.write()], root, "--grid-ms", "1000")
    raw = subprocess.run(["zstd", "-dc", out + ".grid.zst"], capture_output=True, check=True).stdout
    recs = [struct.unpack_from("<qqqiiiiiiIHBB", raw, o) for o in range(0, len(raw), 56)]
    check("grid record count", len(recs), 3)
    t = [r[0] for r in recs]
    check("grid slot times", t, [ns(5), ns(7), ns(9)])
    s5, s7, s9 = recs
    check("slot 5 quote", (s5[1], s5[2], s5[4], s5[5], s5[11]), (px(100.5), px(101.0), 7, 1, 1))
    # OFI at 5.7: bid rises 100 -> 100.5 with 7: +7
    check("slot 5 ofi", s5[6], 7)
    check("slot 5 nupd", s5[9], 3)
    check("slot 7 quote", (s7[1], s7[2], s7[4], s7[5]), (px(100.5), px(101.0), 7, 3))
    check("slot 7 ofi", s7[6], -2)              # offer size 1 -> 3 at the same price
    check("slot 9 volume", (s9[7], s9[8], s9[10]), (3 - 2, 5, 2))


def case_warmup_tail(root):
    """Warmup prefixes build state without output; tail prefixes resolve horizons only."""
    w = Ext(root, "20250202", "235000")
    w.b(-300.5, 1, -300.5, 1, 1, 0, "0", 100.0, 5)
    w.b(-300.5, 1, -300.5, 2, 1, 0, "1", 100.5, 5)
    a = Ext(root, "20250203", "000000")
    a.tr(590.5, 2, 590.5, 3, 100.5, 4, 1)
    tl = Ext(root, "20250203", "001000")
    tl.b(640.5, 3, 640.5, 4, 1, 1, "1", 100.5, 9)
    out, _, _ = run([w.write(), a.write(), tl.write()], root, "--warmup", "1", "--tail", "1")
    rows = read_tsv(out + ".bkt.tsv")
    check("warmup: only the metric window", [r["t"] for r in rows], [T0, T0 + 300])
    check("warmup: state carried in", [r["valid_s"] for r in rows], [300.0, 300.0])
    check("tail: 60 s horizon resolved", rows[1]["q_h60"], 4)
    check("tail: realized spread", float(rows[1]["rs60_bps"]), 2 * (100.5 - 100.25) / 100.25 * 1e4)


def case_hole(root):
    """A failed extract (.err without .done) makes every book unknown until rebuilt."""
    a = Ext(root, "20250203", "000000")
    a.b(1.5, 1, 1.5, 1, 1, 0, "0", 100.0, 5)
    a.b(1.5, 1, 1.5, 2, 1, 0, "1", 100.5, 5)
    pa = a.write()
    pb = os.path.join(root, "20250203", "001000")
    open(pb + ".err", "w").close()
    out, _, err = run([pa, pb], root)
    rows = read_tsv(out + ".bkt.tsv")
    check("hole: valid before", [r["valid_s"] for r in rows[:2]], [298.5, 300.0])
    check("hole: unknown after", [(r["valid_s"], r["unconf_s"]) for r in rows[2:]], [(0.0, 300.0), (0.0, 300.0)])
    check("hole counted", "holes=1" in err, True)


def main():
    for b in (BOOK, MDP3X):
        if not os.path.exists(b):
            raise SystemExit(f"missing {b}; run scripts/build.sh")
    with tempfile.TemporaryDirectory() as root:
        for name, fn in (("core", case_core), ("actions", case_actions), ("implied", case_implied_grid),
                         ("warmup", case_warmup_tail), ("hole", case_hole)):
            d = os.path.join(root, name)
            os.makedirs(d)
            print(f"--- {name}")
            r = fn(d)
            if name == "core":
                prefixes, out = r
                for ext in (".bkt.tsv", ".qc.tsv"):
                    shutil.copy(out + ext, out + ext + ".bin")
                print("--- pk")
                case_pk(d, prefixes, out)
    print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'all checks passed'}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
