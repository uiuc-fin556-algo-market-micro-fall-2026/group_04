#!/usr/bin/env python3
"""Known-answer test of analysis/strategy_grid.py on synthetic 5-minute buckets.

Three products (ES, NQ, CL) on the weekdays 2025-02-24 .. 2025-03-21 (US clocks change on 03-10),
with 03-12 missing from the data (no buckets at all) and CL thin on 03-18. Session times are
hard-coded here in UTC (not taken from clock.py): Tokyo open A = 00:00, London L = 08:00,
New York N = 14:30 before 03-10 and 13:30 after; ES closes at N + 6.5 h, CL at N + 5 h.
Prices are log-jumps (in bps) at mid-bucket times; the price at a 5-minute boundary T is the
product of all jumps before T. Date k has sign s = +1/-1 (alternating) and size m = 1 + k % 3.

  ES   A+0:30 +5sm, L+3:00 +3sm, N+0:02:30 +4sm (open flow, buy/sell/OFI/L1 imbalance sign s,
       OFI size 20m), N+0:12:30 -2sm (reversal), N+3:00 +6sm, C-0:12:30 +7sm; on k % 4 == 1 a
       pair divergence at L+4:02:30 +30 bps and a partial reversal at L+4:17:30 -15 bps.
  NQ   seeded noise only (so the pair statistic has a spread).
  CL   europe: breakout L+0:27:30 +20s; then L+0:42:30 +10s (even k) or -30s (odd k);
       us shock at N+2:02:30 +40s (1-second variance of that bucket set huge: must not enter the
       volatility estimate), reversal N+2:07:30 -20s; k % 3 == 1: a second shock N+2:12:30 +40s
       (inside the hold, must be skipped); k % 3 == 0: depth 20 instead of 100 in the shock bucket.

Expected trades are recomputed here from the price path for selected rules of every family, plus
invariants on all trades (no entry before the signal, no overlapping positions, eligibility, costs),
the entry-delay run, equal-weight groups, the in-sample pick, the bootstrap and the deflated Sharpe,
and an end-to-end run of the script.

Run: python3 tests/test_strategy_grid.py
"""
import datetime as dt
import math
import os
import random
import subprocess
import sys
import tempfile
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "analysis"))
import strategy_grid as G  # noqa: E402
import strategies as S1  # noqa: E402
from clock import load_config  # noqa: E402

FAILS = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


B = 300
D0 = dt.date(2025, 2, 24)
ALLDAYS = [D0 + dt.timedelta(days=i) for i in range(26)]
MISSING = dt.date(2025, 3, 12)
DATES = [d for d in ALLDAYS if d.weekday() < 5 and d != MISSING]
THIN = {("CL", dt.date(2025, 3, 18))}
P = {"ES": dict(sid=1001, contract="ESH5", base=5000.0, mult=50, rs=0.5, close_h=6.5),
     "NQ": dict(sid=1002, contract="NQH5", base=20000.0, mult=20, rs=0.6, close_h=6.5),
     "CL": dict(sid=2001, contract="CLJ5", base=70.0, mult=1000, rs=2.0, close_h=5.0)}
RV = 4e-8                                     # (2 bps)^2 per 5 minutes
FEE = 2.50


def utc(d, hours):
    return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() + hours * 3600)


def T(d):
    ny = 14.5 if d < dt.date(2025, 3, 10) else 13.5
    return dict(A=utc(d, 0), L=utc(d, 8.0), N=utc(d, ny), C_ES=utc(d, ny + 6.5), C_CL=utc(d, ny + 5.0))


def sm(k):
    return (1 if k % 2 == 0 else -1), 1 + k % 3


JUMPS = defaultdict(list)          # product -> [(time, bps)]
FLOW = {}                          # (sid, bucket) -> (sign, ofi)
DEPTH_LOW, RV_HIGH = set(), set()
for k, d in enumerate(DATES):
    s, m = sm(k)
    t = T(d)
    A, L, N = t["A"], t["L"], t["N"]
    JUMPS["ES"] += [(A + 1800 + 150, 5 * s * m), (L + 3 * 3600 + 150, 3 * s * m), (N + 150, 4 * s * m),
                    (N + 750, -2 * s * m), (N + 3 * 3600 + 150, 6 * s * m), (t["C_ES"] - 750, 7 * s * m)]
    FLOW[(1001, N)] = (s, 20 * s * m)
    if k % 4 == 1:
        Pp = L + 4 * 3600
        JUMPS["ES"] += [(Pp + 150, 30.0), (Pp + 300 + 750, -15.0)]
    if ("CL", d) not in THIN:
        JUMPS["CL"] += [(L + 1650, 20 * s), (L + 2550, 10 * s if k % 2 == 0 else -30 * s)]
        Ts = N + 2 * 3600 + 300
        JUMPS["CL"] += [(Ts - 150, 40 * s), (Ts + 150, -20 * s)]
        RV_HIGH.add((2001, Ts - 300))
        if k % 3 == 1:
            JUMPS["CL"].append((Ts + 450, 40 * s))
        if k % 3 == 0:
            DEPTH_LOW.add((2001, Ts - 300))
rng = random.Random(7)
t_first, t_last = utc(D0 - dt.timedelta(days=3), 0), utc(ALLDAYS[-1] + dt.timedelta(days=2), 0)
JUMPS["NQ"] = [(t + 150, rng.gauss(0, 0.3)) for t in range(t_first, t_last, B)]
for p in JUMPS:
    JUMPS[p].sort()


def cum(prod, Tm):
    return sum(j for tau, j in JUMPS[prod] if tau < Tm)


def lr(prod, a, b):
    return cum(prod, b) - cum(prod, a)


def price(prod, Tm):
    return P[prod]["base"] * math.exp(cum(prod, Tm) / 1e4)


def cost(prod, t_in):
    return P[prod]["rs"] + 2 * FEE / (price(prod, t_in) * P[prod]["mult"]) * 1e4


def build_bk():
    bk = {}
    for prod, p in P.items():
        sid, js, ji, c = p["sid"], JUMPS[prod], 0, 0.0
        for t in range(t_first, t_last, B):
            c_o = c
            while ji < len(js) and js[ji][0] < t + B:
                c += js[ji][1]
                ji += 1
            if dt.datetime.fromtimestamp(t, dt.timezone.utc).date() == MISSING:
                continue
            mo, mc = p["base"] * math.exp(c_o / 1e4), p["base"] * math.exp(c / 1e4)
            fs, ofi = FLOW.get((sid, t), (0, 0))
            buy, sell = (15, 5) if fs > 0 else (5, 15) if fs < 0 else (10, 10)
            dep = 20.0 if (sid, t) in DEPTH_LOW else 100.0
            rv = 1e-4 if (sid, t) in RV_HIGH else RV
            vals = dict(valid_s=300.0, rspread_bps=p["rs"], mid_o=mo, mid_c=mc, buy_vol=buy, sell_vol=sell,
                        ofi1=float(ofi), mid_h=max(mo, mc) * (1 + 2e-4), mid_l=min(mo, mc) * (1 - 2e-4),
                        imb1=0.3 * fs, bd5=dep, ad5=dep, d5_s=300.0, rv1s=rv, n_rv=300.0)
            bk[(sid, t)] = tuple(float(vals[f]) for f in G.FIELDS)
    return bk


def front_map():
    return {(prod, d): p["sid"] for prod, p in P.items() for d in DATES if (prod, d) not in THIN}


def cfg_map():
    return {p["sid"]: dict(group="x", contract=p["contract"], tick=0.01, display=1.0, product=prod)
            for prod, p in P.items()}


def by_rule(trades, rule, unit):
    return {r[2]: r for r in trades.get(rule, []) if r[1] == unit}


def close(a, b, tol=1e-7):
    return abs(a - b) <= tol * max(1.0, abs(b))


def main():
    keys = G.rule_keys()
    check(len(keys) == 888 and len(set(keys)) == 888, f"888 distinct rules ({len(keys)})")

    bk, front, cfg = build_bk(), front_map(), cfg_map()
    ctx = G.Ctx(cfg, front, bk, FEE)
    acc, trades = G.run_all(ctx)
    allt = [r for v in trades.values() for r in v]
    print(f"     {len(allt)} synthetic trades in {len(trades)} rules")

    # Consistency with Stage 4's trade arithmetic.
    d = DATES[3]
    a, b = T(d)["N"] + 300, T(d)["N"] + 1200
    lg = ctx.leg("ES", 1001, a, b)
    ref = S1.trade(ctx.mkt, cfg, FEE, "x", "ES", d, 1001, 1.0, a, b)
    check(lg is not None and close(lg[0], ref["gross_bps"]) and close(lg[1], ref["spread_bps"] + ref["fee_bps"]),
          "leg() = strategies.trade() for a long position")

    # Invariants over every trade.
    ks = set(keys)
    check(all(r[0] in ks for r in allt), "every traded rule is in rule_keys()")
    check(all(r[3] <= r[4] < r[5] for r in allt), "t_sig <= t_in < t_out for every trade")
    elig = {(p, d) for (p, d) in front}
    ok_el = all(((r[1], r[2]) in elig) if "/" not in r[1] else
                all((u, r[2]) in elig for u in r[1].split("/")) for r in allt)
    check(ok_el and all(r[2].weekday() < 5 for r in allt), "trades only on eligible weekday product-dates")
    check(not any(r[1] == "CL" and r[2] == dt.date(2025, 3, 18) for r in allt), "no CL trade on its thin date")
    check(all(r[8] > 0 and r[7] == r[7] for r in allt), "every trade has a positive cost and a finite gross")
    overlap = False
    for rule, rs in trades.items():
        if rule.split("|")[0] in ("shock", "pairs"):
            by = defaultdict(list)
            for r in rs:
                by[r[1]].append(r)
            for v in by.values():
                v.sort(key=lambda r: r[4])
                overlap |= any(v[i + 1][4] < v[i][5] for i in range(len(v) - 1))
    check(not overlap, "shock / pairs: one position at a time")

    def expect(rule, unit, cases, label):
        """cases: date -> (t_sig, t_in, t_out, pos) or None (no trade)."""
        got = by_rule(trades, rule, unit)
        bad = []
        for d, c in cases.items():
            g = got.get(d)
            if c is None:
                if g is not None:
                    bad.append((d, "unexpected trade"))
                continue
            t_sig, t_in, t_out, pos = c
            prod = unit
            if g is None:
                bad.append((d, "missing"))
            elif (g[3], g[4], g[5], g[6]) != (t_sig, t_in, t_out, pos):
                bad.append((d, "times/pos", g[3:7], c))
            elif not (close(g[7], pos * lr(prod, t_in, t_out)) and close(g[8], cost(prod, t_in))):
                bad.append((d, "gross/cost", g[7], pos * lr(prod, t_in, t_out), g[8], cost(prod, t_in)))
        extra = set(got) - set(cases)
        check(not bad and not extra, f"{label}: {sum(c is not None for c in cases.values())} trades exact"
              + (f" -- {bad[:2]} extra {sorted(extra)[:2]}" if bad or extra else ""))

    # open: reversal after the New York open.
    cases, cases_v = {}, {}
    for k, d in enumerate(DATES):
        s, m = sm(k)
        N = T(d)["N"]
        cases[d] = (N + 300, N + 300, N + 1200, -1 if lr("ES", N, N + 300) > 0 else 1)
        cases_v[d] = (N + 300, N + 300, N + 1200, -s)
    expect("open|us|W5|ret|H15|against|all", "ES", cases, "open us W5 ret H15 against")
    expect("open|us|W5|vimb|H15|against|all", "ES", cases_v, "open us W5 aggressor imbalance against")
    expect("open|us|W5|limb|H15|against|all", "ES", cases_v, "open us W5 L1 imbalance against")
    g_with = by_rule(trades, "open|us|W5|ret|H15|with|all", "ES")
    g_ag = by_rule(trades, "open|us|W5|ret|H15|against|all", "ES")
    check(all(close(g_with[d][7], -g_ag[d][7]) for d in g_ag) and len(g_with) == len(DATES),
          "open: 'with' is the mirror of 'against'")
    # strong filter: 2/3 quantile of the previous dates only (none in the first 10 dates).
    hist, cases = [], {}
    for k, d in enumerate(DATES):
        s, m = sm(k)
        x, N = 20 * m, T(d)["N"]
        cut = sorted(hist[-20:])[min(len(hist[-20:]) - 1, 2 * len(hist[-20:]) // 3)] if len(hist) >= 10 else None
        cases[d] = (N + 300, N + 300, N + 1200, -s) if cut is not None and x >= cut else None
        hist.append(x)
    expect("open|us|W5|ofi|H15|against|strong", "ES", cases, "open strong OFI filter (prior dates only)")

    # intraday: previous close -> NY 10:00, trade the last 30 minutes. The previous business day's
    # prices come from the buckets even before the first analysis date (02-21 here); no signal after
    # the missing date (03-12 has no buckets) or when the signal return is exactly zero.
    cases = {}
    for k, d in enumerate(DATES):
        t = T(d)
        pb = G.prev_bday(d)
        a = T(pb)["N"] + int(6.5 * 3600)
        r = lr("ES", a, t["N"] + 1800)
        if pb == MISSING or r == 0:
            cases[d] = None
            continue
        cases[d] = (t["N"] + 1800, t["C_ES"] - 1800, t["C_ES"], 1 if r > 0 else -1)
    check(cases[dt.date(2025, 2, 24)] is not None, "intraday: 02-24 uses the 02-21 close from the buckets")
    expect("intraday|pc_o30|last30|with", "ES", cases, "intraday prev close -> 10:00 NY, last 30 min")

    # relay: previous New York session -> first hour of Tokyo (Friday -> Monday; none after 03-12).
    cases = {}
    for k, d in enumerate(DATES):
        pb = G.prev_bday(d)
        a, b = T(pb)["N"], T(pb)["N"] + int(6.5 * 3600)
        A = T(d)["A"]
        r = lr("ES", a, b)
        if pb == MISSING or r == 0:          # 02-21 is flat in the synthetic data
            cases[d] = None
            continue
        cases[d] = (b, A, A + 3600, -1 if r > 0 else 1)
    expect("relay|us>asia|first60|against", "ES", cases, "relay previous US -> Asia first 60 min, against")
    check(cases[dt.date(2025, 3, 3)] is not None and cases[dt.date(2025, 3, 13)] is None,
          "relay: Monday uses Friday; the date after a missing date has no signal")

    # drift.
    cases = {d: (T(d)["L"] - 3600, T(d)["L"] - 3600, T(d)["L"] + 3600, 1) for d in DATES}
    expect("drift|ldn_open|long", "ES", cases, "drift London open +/- 60 min long")

    # orb on CL in the European session.
    for rule, fn in (("orb|europe|W15|exit60|stop_none|break", lambda k, s, L: (L + 5400, s)),
                     ("orb|europe|W15|exit60|stop_range|break",
                      lambda k, s, L: (L + 2700 if k % 2 else L + 5400, s)),
                     ("orb|europe|W15|exit60|stop_range|fade",
                      lambda k, s, L: (L + 5400 if k % 2 else L + 2700, -s))):
        cases = {}
        for k, d in enumerate(DATES):
            if ("CL", d) in THIN:
                continue
            s, _ = sm(k)
            L = T(d)["L"]
            t_out, pos = fn(k, s, L)
            cases[d] = (L + 1800, L + 1800, t_out, pos)
        expect(rule, "CL", cases, rule)

    # shock on CL in the US session.
    for rule, sel in (("shock|us|L1|k4|all|H15|against", lambda k: True),
                      ("shock|us|L1|k4|thin|H15|against", lambda k: k % 3 == 0)):
        cases = {}
        for k, d in enumerate(DATES):
            if ("CL", d) in THIN:
                continue
            s, _ = sm(k)
            Ts = T(d)["N"] + 2 * 3600 + 300
            cases[d] = (Ts, Ts, Ts + 900, -s) if sel(k) else None
        expect(rule, "CL", cases, rule + " (second shock skipped, shock bucket out of the volatility)")
    g = by_rule(trades, "shock|us|L1|k4|all|H60|with", "CL")
    check(all(len([r for r in trades["shock|us|L1|k4|all|H60|with"] if r[1] == "CL" and r[2] == d]) == 1 for d in g),
          "shock H60: one trade per date despite the reversal and second shock")

    # pairs: ES jumps alone; converge shorts ES and buys NQ.
    pr = by_rule(trades, "pairs|europe|L6|k3|H30|converge", "ES/NQ")
    pv = by_rule(trades, "pairs|europe|L6|k3|H30|diverge", "ES/NQ")
    bad = []
    for k, d in enumerate(DATES):
        if k % 4 != 1:
            continue
        Tp = T(d)["L"] + 4 * 3600 + 300
        r = [x for x in trades["pairs|europe|L6|k3|H30|converge"] if x[2] == d and x[3] == Tp]
        if len(r) != 1:
            bad.append((d, "missing"))
            continue
        r = r[0]
        exp = -1 * (lr("ES", Tp, Tp + 1800) - lr("NQ", Tp, Tp + 1800))
        if (r[4], r[5], r[6]) != (Tp, Tp + 1800, -1) or not close(r[7], exp) or \
                not close(r[8], cost("ES", Tp) + cost("NQ", Tp)):
            bad.append((d, r[3:9], exp))
    check(not bad and len(pr) > 0, f"pairs ES/NQ planted divergence: converge trade exact ({bad[:2]})")
    check(all(close(pv[d][7], -pr[d][7]) and pv[d][6] == -pr[d][6] for d in pr), "pairs: diverge mirrors converge")

    # Entry delay: every entry 5 minutes after the signal, same exits for fixed-time rules.
    ctx_d = G.Ctx(cfg, front, bk, FEE, delay=G.DELAY_S)
    _, tr_d = G.run_all(ctx_d)
    alld = [r for v in tr_d.values() for r in v]
    check(all(r[4] - r[3] >= G.DELAY_S for r in alld), "delay run: t_in >= t_sig + 300 for every trade")
    a0, ad = by_rule(trades, "drift|ldn_open|long", "ES"), by_rule(tr_d, "drift|ldn_open|long", "ES")
    check(all(ad[d][4] == a0[d][4] + 300 and ad[d][5] == a0[d][5] for d in a0), "delay run: same exit, entry +5 min")

    # Equal-weight groups over eligible units (CL thin on 03-18 is left out of the mean).
    cal, el = G.calendar(ctx)
    ser = G.build_series(ctx, acc, cal, el)
    rule = "drift|ldn_open|long"
    net = {(r[1], r[2]): r[7] - r[8] for r in trades[rule]}
    bad = []
    for i, d in enumerate(cal):
        us = [p for p in P if (p, d) in front]
        exp = sum(net.get((u, d), 0.0) for u in us) / len(us)
        if not close(ser[(rule, "ALL")][i][0], exp):
            bad.append(d)
    check(cal == DATES and not bad, "ALL group = mean over eligible products, calendar = data weekdays")
    check((rule, "equity") in ser and (rule, "energy") not in ser and (rule, "CL") in ser,
          "groups: classes with 2+ units, single products")

    # In-sample pick ignores the out-of-sample and needs enough active days.
    mk = lambda t_in, act, t_out: {"in": dict(t=t_in, active=act), "out": dict(t=t_out), "all": dict(t=t_out)}  # noqa: E731
    st = {"a": mk(3.0, 9, -1.0), "b": mk(2.0, 9, 9.0), "c": mk(5.0, 5, 9.0)}
    check(G.pick(["a", "b", "c"], st) == "a", "pick(): largest in-sample t with >= 8 active days")

    # Bootstrap: a series with a large mean is significant, noise is not; centring matters.
    r2 = random.Random(3)
    xs1 = [1.0 + r2.gauss(0, 1) for _ in range(60)]
    xs2 = [r2.gauss(0, 1) for _ in range(60)]
    mx = G.boot_max_t([xs1, xs2], 199)
    t1, t2 = G.fstats(xs1)[2], G.fstats(xs2)[2]
    p1 = (1 + sum(m >= abs(t1) for m in mx)) / 200
    p2 = (1 + sum(m >= abs(t2) for m in mx)) / 200
    check(t1 > 5 and p1 < 0.01 and p2 > 0.2 and max(mx) < 6, f"bootstrap max-|t|: p(drift) {p1:.3f}, p(noise) {p2:.3f}")
    check(G.boot_max_t([xs1], 50) == G.boot_max_t([xs1], 50), "bootstrap is reproducible (fixed seed)")

    # Deflated Sharpe on a two-point series (skew 0, kurtosis 1): PSR = Phi(SR sqrt(n - 1)).
    n, mu, a_ = 20, 0.1, 1.0
    xs = [mu + a_ if i % 2 == 0 else mu - a_ for i in range(n)]
    sr = mu / (a_ * math.sqrt(n / (n - 1)))
    dsr1, psr, sr0 = G.dsr(xs, [sr])
    check(close(psr, G.NORM.cdf(sr * math.sqrt(n - 1)), 1e-9) and close(dsr1, psr, 1e-12),
          f"DSR with one trial = PSR(0) = {psr:.4f}")
    dsr2, _, sr0b = G.dsr(xs, [sr, 0.3, -0.2, 0.1, 0.25])
    check(sr0b > 0 and dsr2 < dsr1, f"DSR falls with more, dispersed trials ({dsr2:.4f} < {dsr1:.4f})")

    # End to end through the files.
    with tempfile.TemporaryDirectory() as tmp:
        cols = ["t", "sid", "trading_s"] + list(reversed(G.FIELDS))
        bkt = os.path.join(tmp, "all.bkt.tsv")
        with open(bkt, "w") as f:
            f.write("\t".join(cols) + "\n")
            for (sid, t), v in sorted(bk.items()):
                vals = dict(zip(G.FIELDS, v))
                f.write("\t".join([str(t), str(sid), "300"] + [repr(vals[c]) for c in cols[3:]]) + "\n")
        cfgp = os.path.join(tmp, "sids.txt")
        with open(cfgp, "w") as f:
            f.write("# sid group contract tick display\n")
            for p in P.values():
                f.write(f"{p['sid']} x {p['contract']} 0.01 1\n")
        frp = os.path.join(tmp, "front.tsv")
        with open(frp, "w") as f:
            f.write("product\tsession_date\tsid\tcontract\tvolume\tthin\n")
            for prod, p in P.items():
                for d in DATES:
                    f.write(f"{prod}\t{d}\t{p['sid']}\t{p['contract']}\t1000\t{int((prod, d) in THIN)}\n")
        out = os.path.join(tmp, "out")
        cp = subprocess.run([sys.executable, os.path.join(ROOT, "analysis", "strategy_grid.py"), cfgp, bkt, frp,
                             out, "2.50", "50"], capture_output=True, text=True)
        check(cp.returncode == 0, "script runs end to end" + ("" if cp.returncode == 0 else ": " + cp.stderr[-500:]))
        if cp.returncode == 0:
            md = open(os.path.join(out, "summary.md")).read()
            check(all(h in md for h in ("## 1.", "## 2.", "## 3.", "## 4.")), "summary.md has its four sections")
            sel = open(os.path.join(out, "selected.tsv")).read().strip().split("\n")
            check(len(sel) == 15, f"selected.tsv: 14 tests ({len(sel) - 1})")
            rows = [l.split("\t") for l in open(os.path.join(out, "trades_selected.tsv")).read().strip().split("\n")[1:]]
            check(rows and all(close(float(r[9]), float(r[7]) - float(r[8]), 1e-3) for r in rows),
                  f"trades_selected.tsv: net = gross - cost ({len(rows)} trades)")
            grid = [l.split("\t") for l in open(os.path.join(out, "grid.tsv"))]
            hdr = grid[0]
            row = [r for r in grid if r[1] == "drift|ldn_open|long" and r[2] == "ES" and r[3] == "all"]
            exp = sum(r[7] - r[8] for r in trades["drift|ldn_open|long"] if r[1] == "ES") / len(DATES)
            check(len(row) == 1 and close(float(row[0][hdr.index("net")]), exp, 1e-4),
                  "grid.tsv matches the in-memory run (file loader, column order)")
            cfg2 = load_config(cfgp)
            check(set(cfg2) == {1001, 1002, 2001}, "config loads")

    print(f"\n{len(FAILS)} failure(s)")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
