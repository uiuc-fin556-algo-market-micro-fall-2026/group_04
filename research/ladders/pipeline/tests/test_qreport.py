#!/usr/bin/env python3
"""Known-answer test of analysis/pairs_req.py and analysis/qreport.py on hand-built mdp3q output.

Grid phantoms (ES, one session date, Asia): 20 posted; one MBO fill after 0.5 s (markout +0.5 tick at the
fill, -0.5 tick at 60 s), one L2p-only fill after 100 s by trade-through on a level whose MBO view did not
match MBP. q.tsv: FIFO counts on the front SecurityID plus a non-front row that must be ignored. ice.tsv:
one iceberg, mid +1 tick after 1 s and -2 ticks after 60 s. Pairs: an ES/RTY trade (IS) and an NQ/RTY
trade (OOS) from a trades_selected.tsv that also lists the first trade twice and another rule; leg costs
worked out by hand below for three execution variants.

Run: python3 tests/test_qreport.py
"""
import datetime as dt
import math
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NS = 10**9
FAILS = []
MODELS = ("mbo", "l2c", "l2p")
SNAP = (1, 5, 10, 30, 60, 120, 300)
HDR = (["date", "req", "sid", "product", "side", "t_dec", "state", "dec_bid", "dec_ask", "dec_bq", "dec_aq", "px",
        "mbp_q0", "mbp_n0", "known_q0", "known_n0", "mid2_arr"]
       + [f"{m}_{c}" for m in MODELS for c in ("filled", "dt", "reason", "mid2", "mid2_100", "mid2_1000", "mid2_5000",
                                                 "mid2_30000", "mid2_60000")]
       + ["mbo_jump", "mbo_ahead_at_fill"] + [f"{s}_{k}s" for k in SNAP for s in ("bid", "ask")])
NULL = str(2**63 - 1)


def check(name, got, want, tol=1e-6):
    if isinstance(want, float):
        ok = (math.isnan(want) and math.isnan(got)) or abs(got - want) <= tol * max(1.0, abs(want))
    else:
        ok = got == want
    print(("ok   " if ok else "FAIL ") + f"{name}: got {got!r} want {want!r}")
    if not ok:
        FAILS.append(name)


def M(x):
    """PRICE9 mantissa of a real price with display factor 0.01."""
    return int(round(x * 100)) * NS


def ph(**kw):
    r = {c: "0" for c in HDR}
    r.update(date="20250304", req="-1", state="1", mbp_q0="5", mbp_n0="2", known_q0="5", known_n0="2", mbo_jump="0",
             mbo_ahead_at_fill="0")
    for m in MODELS:
        r[f"{m}_dt"] = "-1"
    for k in SNAP:
        r[f"bid_{k}s"] = r[f"ask_{k}s"] = NULL
    r.update({k: str(v) for k, v in kw.items()})
    return r


def ts(y, mo, d, h, mi=0):
    return int(dt.datetime(y, mo, d, h, mi, tzinfo=dt.timezone.utc).timestamp())


def main():
    tmp = tempfile.mkdtemp(prefix="qreport_test_")
    try:
        qd = os.path.join(tmp, "q")
        os.makedirs(qd)
        open(os.path.join(tmp, "sids.txt"), "w").write("1 ES ESM5 25 0.01\n2 RTY RTYM5 10 0.01\n3 NQ NQM5 25 0.01\n")
        with open(os.path.join(tmp, "front.tsv"), "w") as f:
            f.write("product\tsession_date\tsid\tcontract\tvolume\tthin\n")
            for d in ("2025-03-04", "2025-03-05", "2025-03-11", "2025-03-12"):
                for p, s in (("ES", 1), ("RTY", 2), ("NQ", 3)):
                    f.write(f"{p}\t{d}\t{s}\t{p}M5\t1000\t0\n")
        # ---- pairs: trades and requests
        T1, T2 = ts(2025, 3, 4, 15), ts(2025, 3, 11, 15)
        rule = "pairs|us|L12|k3|H60|converge"
        with open(os.path.join(tmp, "trades.tsv"), "w") as f:
            f.write("rule\tunit\tsession_date\tt_sig\tt_in\tt_out\tpos\tgross_bps\tcost_bps\tnet_bps\n")
            f.write(f"{rule}\tES/RTY\t2025-03-04\t{T1}\t{T1}\t{T1 + 3600}\t1\t5.0\t3.0\t2.0\n")
            f.write(f"{rule}\tES/RTY\t2025-03-04\t{T1}\t{T1}\t{T1 + 3600}\t1\t5.0\t3.0\t2.0\n")   # listed twice
            f.write(f"other|rule\tES/RTY\t2025-03-04\t{T1}\t{T1}\t{T1 + 600}\t1\t1.0\t3.0\t-2.0\n")
            f.write(f"{rule}\tNQ/RTY\t2025-03-11\t{T2}\t{T2}\t{T2 + 3600}\t-1\t1.0\t3.0\t-2.0\n")
        p = subprocess.run([sys.executable, os.path.join(ROOT, "analysis", "pairs_req.py"), os.path.join(tmp, "trades.tsv"),
                            os.path.join(tmp, "pairs")], capture_output=True, text=True)
        print(p.stderr.strip())
        req = [l.split() for l in open(os.path.join(tmp, "pairs.req"))]
        check("requests (2 trades x 4)", len(req), 8)
        check("trade 0 leg A entry", req[0], ["0", "ES", str(T1 * NS), "1"])
        check("trade 0 leg B entry", req[1], ["1", "RTY", str(T1 * NS), "-1"])
        check("trade 0 leg A exit", req[2], ["2", "ES", str((T1 + 3600) * NS), "-1"])
        check("trade 1 leg A entry (pos -1)", req[4], ["4", "NQ", str(T2 * NS), "-1"])

        # ---- mdp3q output, date 1 (2025-03-04)
        tA = ts(2025, 3, 4, 1) * NS                              # Asia
        rows = [ph(sid=1, product="ES", side=1, t_dec=tA, dec_bid=M(5800), dec_ask=M(5800.25), dec_bq=5, dec_aq=5,
                   px=M(5800), mbo_filled=1, mbo_dt=NS // 2, mbo_reason=1, mbo_mid2=M(5800) + M(5800.25),
                   mbo_mid2_60000=M(5799.75) + M(5800), l2c_filled=1, l2c_dt=20 * NS, l2c_reason=1,
                   l2c_mid2_60000=M(5799.75) + M(5800)),
                ph(sid=1, product="ES", side=-1, t_dec=tA, px=M(5800.25), known_q0=4, l2p_filled=1, l2p_dt=100 * NS,
                   l2p_reason=2, l2p_mid2_60000=M(5800.25) + M(5800.5))]
        rows += [ph(sid=1, product="ES", side=1, t_dec=tA + k * 30 * NS, px=M(5800)) for k in range(1, 18)]
        rows.append(ph(sid=1, product="ES", side=1, t_dec=tA + 18 * 30 * NS, px=M(5800), known_n0=1))  # count differs
        # trade 0 legs (ES/RTY, pos +1): entry buy ES / sell RTY at T1, exit at T1 + 3600
        e0, e1 = T1 * NS, (T1 + 3600) * NS
        rows += [
            ph(req=0, sid=1, product="ES", side=1, t_dec=e0, dec_bid=M(5800), dec_ask=M(5800.25), dec_bq=10, dec_aq=30,
               px=M(5800), mbo_filled=1, mbo_dt=5 * NS, mbo_reason=1),
            ph(req=1, sid=2, product="RTY", side=-1, t_dec=e0, dec_bid=M(2000.0), dec_ask=M(2000.1), dec_bq=50, dec_aq=10,
               px=M(2000.1), mbo_filled=1, mbo_dt=40 * NS, mbo_reason=1, bid_10s=M(1999.9), ask_10s=M(2000.0),
               bid_30s=M(1999.8), ask_30s=M(1999.9)),
            ph(req=2, sid=1, product="ES", side=-1, t_dec=e1, dec_bid=M(5810), dec_ask=M(5810.25), dec_bq=10, dec_aq=10,
               px=M(5810.25), bid_10s=M(5809.75), ask_10s=M(5810), bid_30s=M(5809.75), ask_30s=M(5810),
               bid_60s=M(5809.5), ask_60s=M(5809.75)),
            ph(req=3, sid=2, product="RTY", side=1, t_dec=e1, dec_bid=M(2001.0), dec_ask=M(2001.1), dec_bq=10, dec_aq=40,
               px=M(2001.0), mbo_filled=1, mbo_dt=10 * NS, mbo_reason=1, bid_10s=M(2001.1), ask_10s=M(2001.2))]
        with open(os.path.join(qd, "20250304.ph.tsv"), "w") as f:
            f.write("\t".join(HDR) + "\n")
            for r in rows:
                f.write("\t".join(r[c] for c in HDR) + "\n")
        # date 2 (2025-03-11): trade 1 legs, all unfilled, quotes flat
        t2a, t2b = T2 * NS, (T2 + 3600) * NS
        rows2 = []
        for rid, prod, sid, side, t, b, a in ((4, "NQ", 3, -1, t2a, 20000, 20000.25), (5, "RTY", 2, 1, t2a, 2000, 2000.1),
                                              (6, "NQ", 3, 1, t2b, 20000, 20000.25), (7, "RTY", 2, -1, t2b, 2000, 2000.1)):
            kw = {f"{s}_{k}s": M(b if s == "bid" else a) for k in SNAP for s in ("bid", "ask")}
            rows2.append(ph(date="20250311", req=rid, sid=sid, product=prod, side=side, t_dec=t, dec_bid=M(b), dec_ask=M(a),
                            dec_bq=5, dec_aq=5, px=M(b if side > 0 else a), **kw))
        with open(os.path.join(qd, "20250311.ph.tsv"), "w") as f:
            f.write("\t".join(HDR) + "\n")
            for r in rows2:
                f.write("\t".join(r[c] for c in HDR) + "\n")
        qh = ("date\tsid\tproduct\tn46\tn47\tn48\tnew\tupd\tdel\tunknown_upd\tunknown_del\tfills_known\tfills_unknown"
              "\tfifo_levels\tfifo_viol\tfifo_viol_qty\tnonmono_new\tresets\tice_orders\tice_vol\tpass_vol\tcollisions"
              "\tlive_end\n")
        open(os.path.join(qd, "20250304.q.tsv"), "w").write(
            qh + "20250304\t1\tES\t900\t0\t100\t400\t100\t300\t1\t3\t90\t10\t100\t5\t7\t4\t0\t2\t50\t1000\t0\t60\n"
            "20250304\t99\tES\t900\t0\t100\t400\t100\t300\t1\t3\t90\t10\t100\t50\t70\t4\t0\t2\t50\t1000\t0\t60\n")
        open(os.path.join(qd, "20250311.q.tsv"), "w").write(qh)
        m0 = M(5800) * 2
        open(os.path.join(qd, "20250304.ice.tsv"), "w").write(
            "date\tsid\tproduct\tts\tside\tpx\tdisplay\tfilled_before\tmid2_0\tmid2_1s\tmid2_10s\tmid2_60s\n"
            f"20250304\t1\tES\t{tA}\t1\t{M(5800)}\t1\t1\t{m0}\t{m0 + 2 * 25 * NS}\t0\t{m0 - 4 * 25 * NS}\n")
        open(os.path.join(qd, "20250311.ice.tsv"), "w").write(
            "date\tsid\tproduct\tts\tside\tpx\tdisplay\tfilled_before\tmid2_0\tmid2_1s\tmid2_10s\tmid2_60s\n")
        with open(os.path.join(tmp, "grid.tsv"), "w") as f:
            f.write("family\trule\tgroup\tsample\tn\tactive\ttrades\tgross_pt\tcost_pt\tnet\tsd\tt\tsharpe\tq_bh\tp_rw\n")
            for k, (net, sd) in enumerate(((0.1, 1.0), (-0.2, 1.5), (0.05, 0.5), (0.3, 2.0))):
                f.write(f"x\tr{k}\tALL\tall\t60\t30\t40\t1\t1\t{net}\t{sd}\t1\t1\tnan\tnan\n")
            f.write("x\tr9\tALL\tall\t60\t5\t5\t1\t1\t9\t1\t1\t1\tnan\tnan\n")          # < 10 active days: not a trial
        out = os.path.join(tmp, "out")
        p = subprocess.run([sys.executable, os.path.join(ROOT, "analysis", "qreport.py"), "--sids", os.path.join(tmp, "sids.txt"),
                            "--front", os.path.join(tmp, "front.tsv"), "--pairs-map", os.path.join(tmp, "pairs.map.tsv"),
                            "--grid", os.path.join(tmp, "grid.tsv"), "--out", out, qd], capture_output=True, text=True)
        print(p.stderr.strip())
        if p.returncode:
            sys.exit("qreport failed")

        def read(name):
            rr = [l.rstrip("\n").split("\t") for l in open(os.path.join(out, name))]
            return [dict(zip(rr[0], r)) for r in rr[1:]]

        g = {(r["prod"], r["session"], r["model"], r["scope"]): r for r in read("fills.tsv")}
        a = g[("ES", "asia", "mbo", "all")]
        check("ES asia posted", a["n"], "20")
        check("MBO P fill 1 s", float(a["pfill_1s"]), 0.05)
        check("MBO markout at fill (ticks)", float(a["mk_fill"]), 0.5)
        check("MBO markout 60 s", float(a["mk_60s"]), -0.5)
        check("MBO EV60 per posted (one day)", float(a["ev60"]), (-0.5 - 0.2) / 20)
        check("known scope count (quantity and order count must match)", g[("ES", "all", "mbo", "known")]["n"], "18")
        p2 = g[("ES", "all", "l2p", "all")]
        check("L2p P fill 60 s (filled at 100 s)", float(p2["pfill_60s"]), 0.0)
        check("L2p P fill 300 s", float(p2["pfill_300s"]), 0.05)
        check("L2p fill reason trade-through", float(p2["share_through"]), 1.0)
        check("L2p markout 60 s (sell)", float(p2["mk_60s"]), -0.5)
        check("L2c P fill 60 s", float(g[("ES", "all", "l2c", "all")]["pfill_60s"]), 0.05)
        check("pair phantoms not in grid stats (US session absent)", ("ES", "us", "mbo", "all") in g, False)

        fq = read("fifo.tsv")[0]
        check("FIFO rows: front SecurityID only", (fq["prod"], fq["dates"]), ("ES", "1"))
        check("FIFO violation rate", float(fq["fifo_viol_rate"]), 0.05)
        check("FIFO violation volume share", float(fq["fifo_viol_vol_share"]), 0.007)
        check("non-monotone share", float(fq["nonmono_share"]), 0.01)
        check("unknown reference share", float(fq["unknown_share"]), 0.01)
        check("iceberg volume share", float(fq["ice_vol_share"]), 0.05)
        ic = read("icebergs.tsv")[0]
        check("iceberg move 1 s", float(ic["move_1s"]), 1.0)
        check("iceberg move 60 s", float(ic["move_60s"]), -2.0)

        pt = {r["trade"]: r for r in read("pairs_trades.tsv")}
        check("pairs trades", sorted(pt), ["0", "1"])
        t0 = pt["0"]
        mES0, mES1, mR0, mR1 = 5800.125, 5810.125, 2000.05, 2001.05
        gross = ((mES1 / mES0 - 1) - (mR1 / mR0 - 1)) * 1e4
        fees = sum(2.5 / (m * 50) * 1e4 for m in (mES0, mES1, mR0, mR1))      # fee at each leg event's own mid
        check("pairs gross bps", float(t0["gross"]), gross, 1e-5)
        check("pairs fees bps", float(t0["fees"]), fees, 1e-5)
        cross = (0.125 / mES0 + 0.05 / mR0 + 0.125 / mES1 + 0.05 / mR1) * 1e4
        check("cross-only net", float(t0["cross"]), gross - cross - fees, 1e-5)
        rty30 = (0.125 / mES0 + 0.25 / mR0 + 0.125 / mES1 - 0.05 / mR1) * 1e4
        check("RTY passive W30 net", float(t0["RTY|W30|always"]), gross - rty30 - fees, 1e-5)
        qi10 = (-0.125 / mES0 + 0.15 / mR0 + 0.125 / mES1 - 0.05 / mR1) * 1e4     # ES exit: QI 0 is not < 0, cross;
        # RTY exit filled at exactly 10 s counts as filled within 10 s
        check("both legs, QI < 0, W10 net", float(t0["both|W10|qi<0"]), gross - qi10 - fees, 1e-5)
        both60 = (-0.125 / mES0 - 0.05 / mR0 + 0.625 / mES1 - 0.05 / mR1) * 1e4   # RTY entry filled at 40 s <= 60
        check("both legs passive W60 net", float(t0["both|W60|always"]), gross - both60 - fees, 1e-5)
        check("stage-5 numbers carried", (t0["s5_gross"], t0["s5_net"]), ("5", "2"))
        pv = {r["variant"]: r for r in read("pairs_variants_2.tsv")}
        check("variants (1 cross + 2 x 3 x 4)", len(pv), 25)
        check("IS / OOS split", (pv["cross"]["n_IS"], pv["cross"]["n_OOS"]), ("1", "1"))
        summ = open(os.path.join(out, "summary.md")).read()
        check("DSR pool = 4 stage-5 trials + 25 new", "with 4 stage-5 trials + 25 new" in summ, True)

        out2 = os.path.join(tmp, "out2")
        p = subprocess.run([sys.executable, os.path.join(ROOT, "analysis", "qreport.py"), "--sids", os.path.join(tmp, "sids.txt"),
                            "--front", os.path.join(tmp, "front.tsv"), "--pairs-map", os.path.join(tmp, "pairs.map.tsv"),
                            "--grid", os.path.join(tmp, "grid.tsv"), "--grid-skip", "ES", "--out", out2, qd],
                           capture_output=True, text=True)
        if p.returncode:
            sys.exit("qreport --grid-skip failed: " + p.stderr)
        rows2 = [l for l in open(os.path.join(out2, "fills.tsv"))][1:]
        check("--grid-skip ES: no ES grid rows", any(l.startswith("ES\t") for l in rows2), False)
        check("--grid-skip: pairs unchanged", open(os.path.join(out2, "pairs_trades.tsv")).read(),
              open(os.path.join(out, "pairs_trades.tsv")).read())
        check("--grid-skip: FIFO rows kept", open(os.path.join(out2, "fifo.tsv")).read(),
              open(os.path.join(out, "fifo.tsv")).read())
        check("--grid-skip noted in summary", "Grid phantoms skipped (partial-day extract, --grid-skip): ES 20"
              in open(os.path.join(out2, "summary.md")).read(), True)
    finally:
        shutil.rmtree(tmp)
    if FAILS:
        print(f"\n{len(FAILS)} checks failed")
        sys.exit(1)
    print("\nall checks passed")


if __name__ == "__main__":
    main()
