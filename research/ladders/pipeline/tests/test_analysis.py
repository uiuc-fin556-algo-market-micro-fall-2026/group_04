#!/usr/bin/env python3
"""Tests of analysis/clock.py and analysis/leadlag.py on synthetic inputs with known answers.

Run: python3 tests/test_analysis.py   (needs zstd on PATH)
"""
import datetime as dt
import math
import os
import random
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS = []
HDR = ("t sid trading_s valid_s unconf_s spread rspread_bps bq1 aq1 imb1 d5_s bd5 ad5 mid_o mid_h mid_l mid_c rv1s n_rv "
       "n_upd n_l1chg ofi1 n_trd vol buy_vol sell_vol vwap q_es es_bps q_h1 rs1_bps pi1_bps q_h5 rs5_bps pi5_bps "
       "q_h60 rs60_bps pi60_bps").split()


def check(name, got, want, tol=1e-9):
    ok = abs(got - want) <= tol * max(1.0, abs(want)) if isinstance(want, float) else got == want
    print(("ok   " if ok else "FAIL ") + f"{name}: got {got!r} want {want!r}")
    if not ok:
        FAILS.append(name)


def read(path):
    with open(path) as f:
        hdr = f.readline().rstrip("\n").split("\t")
        return [dict(zip(hdr, l.rstrip("\n").split("\t"))) for l in f]


def utc(d, h):
    return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() + h * 3600)


def weekdays(a, b):
    d = a
    while d <= b:
        if d.weekday() < 5:
            yield d
        d += dt.timedelta(days=1)


def case_clock(root):
    cfg = os.path.join(root, "sids.txt")
    with open(cfg, "w") as f:
        f.write("# test\n5002 ES ESH5 25 0.01 .\n4916 ES ESM5 25 0.01 .\n42272 6E 6EH5 0.5 0.0001 .\n")
    days = list(weekdays(dt.date(2025, 3, 3), dt.date(2025, 3, 14))) + list(weekdays(dt.date(2025, 3, 31), dt.date(2025, 4, 4)))
    holiday = dt.date(2025, 3, 5)
    rows = []
    for d in days:
        ny = 13.5 if d >= dt.date(2025, 3, 10) else 14.5
        ldn = 7.0 if d >= dt.date(2025, 3, 31) else 8.0
        for b in range(0, 21 * 12):                       # 00:00-21:00 UTC
            h = b / 12
            t = utc(d, h)
            es_v = 100 if ny <= h < ny + 1 else 10
            fx_v = 100 if ldn <= h < ldn + 1 else 10
            if d == holiday:
                es_v = fx_v = 0.1
            rsp = 0.5 if h < 6 else 0.4
            for sid, v in (((5002 if d < dt.date(2025, 3, 12) else 4916), es_v), ((4916 if d < dt.date(2025, 3, 12) else 5002), 1),
                           (42272, fx_v)):
                r = dict.fromkeys(HDR, "0")
                r.update(t=t, sid=sid, trading_s=300, valid_s=300, spread=25 * (2 if h < 6 else 1), rspread_bps=rsp,
                         bq1=10, aq1=20, imb1=-0.3, d5_s=300, bd5=50, ad5=60, rv1s=1e-8, n_rv=299, vol=v, n_trd=v,
                         q_es=v, es_bps=0.6, q_h60=v, rs60_bps=0.1, pi60_bps=0.5)
                rows.append(r)
    bkt = os.path.join(root, "all.bkt.tsv")
    with open(bkt, "w") as f:
        f.write("\t".join(HDR) + "\n")
        for r in rows:
            f.write("\t".join(str(r[c]) for c in HDR) + "\n")
    out = os.path.join(root, "an")
    p = subprocess.run([sys.executable, os.path.join(ROOT, "analysis", "clock.py"), cfg, bkt, out], capture_output=True, text=True)
    print(p.stdout.strip(), p.stderr.strip())
    check("clock.py exit", p.returncode, 0)

    fr = read(os.path.join(out, "front.tsv"))
    es = {r["session_date"]: r for r in fr if r["product"] == "ES"}
    check("front ES before roll", es["2025-03-11"]["sid"], "5002")
    check("front ES after roll", es["2025-03-12"]["sid"], "4916")
    check("holiday flagged thin", es["2025-03-05"]["thin"], "1")
    check("normal day not thin", es["2025-03-06"]["thin"], "0")

    ss = {(r["product"], r["period"], r["session"], r["metric"]): r for r in read(os.path.join(out, "session_summary.tsv"))}
    check("ES asia rspread", float(ss[("ES", "all", "asia", "rspread_bps")]["mean"]), 0.5)
    check("ES us rspread", float(ss[("ES", "all", "us", "rspread_bps")]["mean"]), 0.4)
    check("ES asia spread ticks", float(ss[("ES", "all", "asia", "spread_ticks")]["mean"]), 2.0)
    check("ES us depth1", float(ss[("ES", "all", "us", "depth1")]["mean"]), 15.0)
    check("holiday excluded from day count", int(ss[("ES", "pre", "us", "rspread_bps")]["n_days"]), 4)
    # US session on a pre day: 6.5 h, one hour at 100 per bucket and 5.5 h at 10
    day_vol = 12 * 100 + (21 * 12 - 12) * 10
    check("ES us volume share (pre)", float(ss[("ES", "pre", "us", "vol_share")]["mean"]), (12 * 100 + 66 * 10) / day_vol, 1e-6)

    dst = {(r["product"], r["window_utc"], r["metric"], r["contrast"]): r for r in read(os.path.join(out, "dst_tests.tsv"))}
    up = float(dst[("ES", "us_open_1330_1430", "vol_share", "mismatch-pre")]["diff"])
    check("ES 13:30 hour jumps when New York shifts", round(up, 6), round((1200 - 120) / day_vol, 6))
    check("ES 07:00 hour flat when London shifts", float(dst[("ES", "ldn_open_0700_0800", "vol_share", "post-mismatch")]["diff"]), 0.0)
    check("6E 07:00 hour jumps when London shifts",
          round(float(dst[("6E", "ldn_open_0700_0800", "vol_share", "post-mismatch")]["diff"]), 6), round((1200 - 120) / day_vol, 6))
    check("6E 13:30 hour flat when New York shifts", float(dst[("6E", "us_open_1330_1430", "vol_share", "mismatch-pre")]["diff"]), 0.0)

    ck = {(r["product"], r["period"], r["tod_utc"]): r for r in read(os.path.join(out, "clock.tsv"))}
    check("clock ES pre 14:30 volume", float(ck[("ES", "pre", "14:30")]["vol"]), 100.0)
    check("clock ES mismatch 13:30 volume", float(ck[("ES", "mismatch", "13:30")]["vol"]), 100.0)
    check("clock ES pre 13:30 volume", float(ck[("ES", "pre", "13:30")]["vol"]), 10.0)
    check("clock ES rvol", float(ck[("ES", "all", "10:00")]["rvol_bps"]), 1.0, 1e-6)
    tests = read(os.path.join(out, "session_tests.tsv"))
    t = [r for r in tests if r["product"] == "ES" and r["period"] == "all" and r["contrast"] == "us-asia" and r["metric"] == "rspread_bps"]
    check("session test present", len(t), 0)      # zero variance across days: no test row
    check("summary written", os.path.exists(os.path.join(out, "summary.md")), True)


def case_leadlag(root):
    cfg = os.path.join(root, "sids.txt")
    with open(cfg, "w") as f:
        f.write("1 AA AAH5 1 1 .\n2 BB BBH5 1 1 .\n3 CC CCH5 1 1 .\n4 DD DDH5 1 1 .\n")
    day = dt.date(2025, 3, 4)
    with open(os.path.join(root, "front.tsv"), "w") as f:
        f.write("product\tsession_date\tsid\tcontract\tvolume\tthin\n")
        for sid, p in ((1, "AA"), (2, "BB"), (3, "CC"), (4, "DD")):
            f.write(f"{p}\t{day}\t{sid}\t{p}H5\t1\t0\n")
    rnd = random.Random(7)
    n = 21 * 3600
    a = [100000]
    for _ in range(n):
        a.append(a[-1] + rnd.choice((-2, 0, 0, 2)))
    base = utc(day, 0) * 10**9
    G = struct.Struct("<qqqiiiiiiIHBB")
    recs = bytearray()
    for s in range(n):
        ts = base + s * 10**9
        recs += G.pack(ts, a[s] - 1, a[s] + 1, 1, 1, 1, 0, 0, 0, 1, 0, 1, 0)
        b = a[max(s - 2, 0)]                                  # BB repeats AA two seconds later
        recs += G.pack(ts, b - 1, b + 1, 2, 1, 1, 0, 0, 0, 1, 0, 1, 0)
        c = 200000 - a[max(s - 1, 0)]                         # CC moves against AA one second later
        recs += G.pack(ts, c - 1, c + 1, 3, 1, 1, 0, 0, 0, 1, 0, 1, 0)
        d = a[max(s - 3, 0)]                                  # DD: microprice = AA three seconds later,
        bid = d - 2 - d % 4                                   # on a coarse 8-wide quote whose mid is not
        recs += G.pack(ts, bid, bid + 8, 4, d - bid, 8 - (d - bid), 0, 0, 0, 1, 0, 1, 0)
    grid = os.path.join(root, "grid")
    os.makedirs(grid)
    subprocess.run(["zstd", "-q", "-o", os.path.join(grid, "20250304.grid.zst")], input=bytes(recs), check=True)
    res = {}
    for kind in ("mid", "micro"):
        out = os.path.join(root, "ll_" + kind)
        p = subprocess.run([sys.executable, os.path.join(ROOT, "analysis", "leadlag.py"), cfg, os.path.join(root, "front.tsv"),
                            grid, out, "2", kind], capture_output=True, text=True)
        print(p.stdout.strip(), p.stderr.strip()[-2000:])
        check(f"leadlag.py {kind} exit", p.returncode, 0)
        res[kind] = ({(r["prod_i"], r["prod_j"], r["period"], r["session"], int(r["lag_s"])): float(r["corr"])
                      for r in read(os.path.join(out, "leadlag_summary.tsv"))},
                     {(r["prod_i"], r["prod_j"]): r for r in read(os.path.join(out, "leaders.tsv"))
                      if r["period"] == "pre" and r["session"] == "asia"})
    sm, ld = res["mid"]
    check("A leads B by 2 s (corr ~1)", round(sm[("AA", "BB", "pre", "us", 2)], 6), 1.0)
    check("lag 0 ~ 0", abs(sm[("AA", "BB", "pre", "us", 0)]) < 0.05, True)
    check("lag -2 ~ 0", abs(sm[("AA", "BB", "pre", "us", -2)]) < 0.05, True)
    check("leaders rows", len(ld), 6)
    check("asymmetry favors A over B", float(ld[("AA", "BB")]["asym2"]) > 0.9, True)
    check("B leads nobody: llr(A,B) large", float(ld[("AA", "BB")]["llr"]) > 100, True)
    check("C moves against A one second later", round(sm[("AA", "CC", "pre", "us", 1)], 3), -1.0)
    check("signed sum is negative for A,C", float(ld[("AA", "CC")]["i_leads"]) < -0.9, True)
    check("squared asymmetry still says A leads C", float(ld[("AA", "CC")]["asym2"]) > 0.9, True)
    check("C leads B (C moves at lag -1 of B)", float(ld[("BB", "CC")]["asym2"]) < -0.9, True)
    check("mid of coarse D tracks A only partly", sm[("AA", "DD", "pre", "us", 3)] < 0.95, True)
    smm, _ = res["micro"]
    check("microprice of D = A three seconds later", round(smm[("AA", "DD", "pre", "us", 3)], 6), 1.0)
    check("microprice leaves A,B unchanged", round(smm[("AA", "BB", "pre", "us", 2)], 6), 1.0)


def main():
    with tempfile.TemporaryDirectory() as root:
        for name, fn in (("clock", case_clock), ("leadlag", case_leadlag)):
            d = os.path.join(root, name)
            os.makedirs(d)
            print(f"--- {name}")
            fn(d)
    print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'all checks passed'}")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
