#!/usr/bin/env python3
"""Known-answer test of analysis/strategies.py on synthetic 5-minute buckets.

Two products (ES, CL) over 13 session dates on both sides of the US (03-10) and UK (03-31)
daylight-saving switches. Session times are hard-coded here in UTC (not taken from clock.py):
New York 09:30 = 14:30 UTC before 03-10, 13:30 after; London 08:00 = 08:00 UTC before 03-31, 07:00 after.
Each date k has a sign s = +1/-1 (alternating) and a size m = 1 + k % 3; the price jumps at
mid-bucket times chosen so that every strategy's trade earns a known gross return:

  asia   00:30  +4 s m bps  (S2 asia: flow over 00:00-00:15 has sign s)      -> S2 asia  +4 m
         03:00 +10 s m                                                        (asia return 14 s m)
  europe L+0:30 -3 s m      (S2 europe: flow over L+0:00-0:15 has sign -s)    -> S2 europe +3 m
         L+1:00 +6 s m      (relay asia->europe: L .. NY 09:30 = +3 s m)       -> S1b a->e +3 m
  us     N+0:30 +5 s m      (S2 us: flow over N+0:00-0:15 has sign s)         -> S2 us    +5 m
         C-0:15 +7 s m      (S1a: prev close -> 10:00 NY = 17 s m; trade C-30m..C) -> S1a +7 m
                            (relay europe->us: europe return 3 s m; us = 12 s m)    -> S1b e->us +12 m
Costs: relative spread ES 0.5 bps, CL 2.0 bps (half on each leg); fee 2.50 USD per side.
Also: CL is thin on 03-12 (skipped, flat that day); ES has no quote around the S1a entry on date 4
(trade skipped) and an invalid bucket just before New York 09:30 on date 2 (price fallback, same answer).

Run: python3 tests/test_strategies.py
"""
import csv
import datetime as dt
import math
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


DATES = [dt.date(2025, 3, d) for d in (3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 31)] + \
        [dt.date(2025, 4, 1), dt.date(2025, 4, 2)]
PRODS = {"ES": dict(sid=1001, contract="ESH5", base=5000.0, mult=50, rs=0.5, close_h=6.5),
         "CL": dict(sid=2001, contract="CLJ5", base=70.0, mult=1000, rs=2.0, close_h=5.0)}
THIN = {("CL", dt.date(2025, 3, 12))}
BASE_G = {"S1a": 7, "S1b_asia_europe": 3, "S1b_europe_us": 12, "S2v_asia": 4, "S2o_asia": 4,
          "S2v_europe": 3, "S2o_europe": 3, "S2v_us": 5, "S2o_us": 5}
B = 300


def utc(d, hours):
    return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() + hours * 3600)


def times(d, close_h):
    ny = 14.5 if d < dt.date(2025, 3, 10) else 13.5
    ldn = 8.0 if d < dt.date(2025, 3, 31) else 7.0
    return utc(d, 0), utc(d, ldn), utc(d, ny), utc(d, ny + close_h)


def build(tmp):
    rows, flows, invalid, missing = [], {}, set(), set()
    for prod, P in PRODS.items():
        jumps = []
        for k, d in enumerate(DATES):
            if (prod, d) in THIN:
                continue
            s, m = (1 if k % 2 == 0 else -1), 1 + k % 3
            A, L, N, C = times(d, P["close_h"])
            jumps += [(A + 1800 + 150, 4 * s * m), (A + 3 * 3600 + 150, 10 * s * m),
                      (L + 1800 + 150, -3 * s * m), (L + 3600 + 150, 6 * s * m),
                      (N + 1800 + 150, 5 * s * m), (C - 900 + 150, 7 * s * m)]
            for o, sign in ((A, s), (L, -s), (N, s)):
                for t in range(o, o + 900, B):
                    flows[(P["sid"], t)] = sign
            if prod == "ES" and k == 2:
                invalid.add((P["sid"], N - B))
            if prod == "ES" and k == 4:
                missing |= {(P["sid"], C - 1800 - B), (P["sid"], C - 1800)}
        jumps.sort()

        def price(T, jumps=jumps, base=P["base"]):
            return base * math.exp(sum(j for tau, j in jumps if tau < T) / 1e4)

        t0, t1 = utc(dt.date(2025, 3, 2), 0), utc(dt.date(2025, 4, 3), 0)
        # cumulative jumps per bucket for speed
        ji, cum = 0, 0.0
        for t in range(t0, t1, B):
            if (P["sid"], t) in missing:
                continue
            cum_o = cum
            while ji < len(jumps) and jumps[ji][0] < t + B:
                cum += jumps[ji][1]
                ji += 1
            mid_o, mid_c = P["base"] * math.exp(cum_o / 1e4), P["base"] * math.exp(cum / 1e4)
            f = flows.get((P["sid"], t), 0)
            buy, sell = (15, 5) if f > 0 else (5, 15) if f < 0 else (10, 10)
            bad = (P["sid"], t) in invalid
            rows.append([t, P["sid"], 300, 0 if bad else 300, "nan" if bad else P["rs"], mid_o, mid_c,
                         buy, sell, 20 * f, 7])
        assert abs(price(t1) - P["base"] * math.exp(cum / 1e4)) < 1e-9
    hdr = ["t", "sid", "trading_s", "valid_s", "rspread_bps", "mid_o", "mid_c", "buy_vol", "sell_vol",
           "ofi1", "n_trd"]
    bkt = os.path.join(tmp, "all.bkt.tsv")
    with open(bkt, "w") as f:
        f.write("\t".join(hdr) + "\n")
        for i, r in enumerate(rows):
            if i == len(rows) // 2:
                f.write("\t".join(hdr) + "\n")          # a repeated header (concatenated files)
            f.write("\t".join(str(x) for x in r) + "\n")
    cfg = os.path.join(tmp, "sids.txt")
    with open(cfg, "w") as f:
        f.write("# sid group contract tick display\n")
        for P in PRODS.values():
            f.write(f"{P['sid']} x {P['contract']} 0.01 1\n")
    front = os.path.join(tmp, "front.tsv")
    with open(front, "w") as f:
        f.write("product\tsession_date\tsid\tcontract\tvolume\tthin\n")
        for prod, P in PRODS.items():
            for d in DATES:
                f.write(f"{prod}\t{d}\t{P['sid']}\t{P['contract']}\t1000\t{int((prod, d) in THIN)}\n")
    return cfg, bkt, front


def main():
    with tempfile.TemporaryDirectory() as tmp:
        cfg, bkt, front = build(tmp)
        out = os.path.join(tmp, "out")
        p = subprocess.run([sys.executable, os.path.join(ROOT, "analysis", "strategies.py"), cfg, bkt, front,
                            out, "2.50"], capture_output=True, text=True)
        print(p.stdout.strip(), p.stderr.strip())
        check(p.returncode == 0, "strategies.py exit 0")
        trades = list(csv.DictReader(open(os.path.join(out, "trades.tsv")), delimiter="\t"))
        summ = list(csv.DictReader(open(os.path.join(out, "summary.tsv")), delimiter="\t"))
        md = open(os.path.join(out, "summary.md")).read()

    n = {}
    for t in trades:
        n[(t["strategy"], t["product"])] = n.get((t["strategy"], t["product"]), 0) + 1
    check(len(trades) == 222, f"222 trades (got {len(trades)})")
    check(n.get(("S1a", "ES")) == 11 and n.get(("S1a", "CL")) == 11,
          "S1a: no trade on the first date, ES date 4 skipped (no quote), CL thin day skipped")
    check(all(n.get((s, "ES")) == 13 and n.get((s, "CL")) == 12 for s in BASE_G if s != "S1a"),
          "other strategies: 13 ES dates, 12 CL dates (thin day skipped); DST windows found the flow")
    check(not any(t["session_date"] == "2025-03-12" and t["product"] == "CL" for t in trades), "no CL trade on thin day")

    kidx = {d.isoformat(): k for k, d in enumerate(DATES)}
    bad_g = bad_pos = bad_cost = 0
    for t in trades:
        k = kidx[t["session_date"]]
        s, m = (1 if k % 2 == 0 else -1), 1 + k % 3
        want_pos = -s if "europe" in t["strategy"] and t["strategy"].startswith("S2") else s
        bad_g += abs(float(t["gross_bps"]) - BASE_G[t["strategy"]] * m) > 1e-6
        bad_pos += int(t["pos"]) != want_pos
        P = PRODS[t["product"]]
        notional, fee = float(t["notional"]), float(t["fee_bps"])
        ok = (abs(float(t["spread_bps"]) - P["rs"]) < 1e-9 and abs(fee - 5 / notional * 1e4) < 1e-3
              and abs(notional / (P["base"] * P["mult"]) - 1) < 0.02
              and abs(float(t["net_bps"]) - (float(t["gross_bps"]) - P["rs"] - fee)) < 1e-3)
        bad_cost += not ok
    bad_t = 0
    for t in trades:
        d = dt.date.fromisoformat(t["session_date"])
        A, L, N, C = times(d, PRODS[t["product"]]["close_h"])
        st = t["strategy"]
        want = {"S1a": (C - 1800, C), "S1b_asia_europe": (L, N), "S1b_europe_us": (N, N + 23400)}.get(st)
        if want is None:
            o = {"asia": A, "europe": L, "us": N}[st.split("_")[1]]
            want = (o + 900, o + 3600)                   # entry only after the 15-minute signal window
        bad_t += (int(t["t_in"]), int(t["t_out"])) != want
    check(bad_t == 0, f"entry/exit times exact, no entry before the signal is known (bad {bad_t})")
    check(bad_g == 0, f"every gross return equals the planted move (bad {bad_g})")
    check(bad_pos == 0, f"every position follows the signal sign (bad {bad_pos})")
    check(bad_cost == 0, f"costs: full spread round trip, fee 2*2.50/notional, net = gross - costs (bad {bad_cost})")
    s2v = [t for t in trades if t["strategy"] == "S2v_us"]
    check(all(abs(abs(float(t["signal"])) - 0.5) < 1e-9 for t in s2v), "S2v signal = (45-15)/60 = 0.5 in size")
    check(all(abs(abs(float(t["signal"])) - 60) < 1e-9 for t in trades if t["strategy"] == "S2o_us"),
          "S2o signal = 3 buckets x 20 OFI")

    R = {(r["strategy"], r["product"], r["sample"]): r for r in summ}
    r_in, r_out, r_all = (R.get(("S2v_us", "ES", s)) for s in ("in", "out", "all"))
    check(r_in and r_out and r_in["n"] == "5" and r_out["n"] == "8", "in sample 5 dates (<= 03-07), out 8 (>= 03-10)")
    ms = [1 + k % 3 for k in range(13)]
    g = 5 * sum(ms) / 13
    check(r_all and abs(float(r_all["gross_bps"]) - g) < 1e-3, f"S2v_us ES mean gross {g:.4f}")
    check(r_all and abs(float(r_all["net_bps"]) - (g - 0.5 - float(r_all["cost_bps"]) + 0.5)) < 1e-3
          and 0.15 < float(r_all["cost_bps"]) - 0.5 < 0.25, "net = gross - cost; ES fee about 0.2 bps")
    ew = R.get(("S2v_us", "ALL_EW", "all"))
    check(ew and ew["n"] == "13", "equal-weight portfolio: 13 days (03-12 has ES only)")
    check(float(r_all["ic"]) > 0, "IC of signal vs return positive")
    qs = [(float(r["p"]), float(r["q_bh_all"])) for r in summ if r["sample"] == "all" and r["p"] != "nan"]
    check(qs and all(q >= p - 1e-12 for p, q in qs), "BH q >= p")
    check("price fallbacks" in md and " 0 price fallbacks" not in md, "fallback used and reported")
    check("| ES |" in md and "notional" in md, "cost sanity table present")
    if FAILS:
        sys.exit(f"{len(FAILS)} checks failed")
    print("all tests passed")


if __name__ == "__main__":
    main()
