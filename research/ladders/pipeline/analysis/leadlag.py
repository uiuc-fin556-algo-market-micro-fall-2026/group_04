#!/usr/bin/env python3
"""Stage 3: cross-product lead-lag of 1-second mid-price returns, by session and period.
Python standard library only.

Usage: python3 analysis/leadlag.py SIDS_CONFIG FRONT_TSV GRID_DIR OUTDIR [PROCS [mid|micro]]

For each UTC date it reads GRID_DIR/YYYYMMDD.grid.zst (mdp3book --grid-ms 1000), keeps the front
month of each product (FRONT_TSV from clock.py, thin days dropped), forward-fills the end-of-second
price, and takes 1-second log returns (none across invalid quotes or a front-month switch). The
price is the mid (default) or the L1 microprice (bid * ask_qty + ask * bid_qty) / (bid_qty + ask_qty),
which moves between tick changes and so reduces the apparent lag of large-tick contracts. For each
session window (clock.py definitions) it accumulates, for every product pair (i, j) and lag k in
-5..5 s, the sums needed for corr(r_i(t), r_j(t + k)); k > 0 means i moves first.

Outputs in OUTDIR:
  leadlag_daily.tsv    per date, session, pair, lag: n, sx, sy, sxx, syy, sxy
  leadlag_summary.tsv  per period, session, pair, lag: pooled correlation
  leaders.tsv          per period, session, pair: corr at lag 0; signed sums of corr over k = 1..5
                       (i first) and k = -5..-1 (j first); sums of squared corr over the same lags
                       (sign-free, so a negatively related pair such as ES/6J is read correctly);
                       their difference asym2 (> 0: i leads), the lead-lag ratio llr = ss_i / ss_j
                       (Huth and Abergel 2014), and a day-clustered z for asym2
"""
import datetime as dt
import math
import operator
import os
import struct
import subprocess
import sys
from array import array
from collections import defaultdict
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from clock import PERIODS, load_config, mean_se, periods_of, session_windows  # noqa: E402

GRID = struct.Struct("<qqqiiiiiiIHBB")
LAGS = range(-5, 6)
NULL_PX = 2**63 - 1
MUL = operator.mul


def load_front(path):
    front = {}
    with open(path) as f:
        next(f)
        for line in f:
            p, sd, sid, _, _, thin = line.rstrip("\n").split("\t")
            if thin == "0":
                front[(int(sid), dt.date.fromisoformat(sd))] = p
    return front


def day_returns(path, day, front, micro=False):
    """product -> (returns, validity) arrays of length 86400 for UTC date `day`."""
    raw = subprocess.run(["zstd", "-dc", path], capture_output=True, check=True).stdout
    base = int(dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc).timestamp())
    nxt = day + dt.timedelta(days=1)
    events = defaultdict(list)                       # product -> [(sec, mid or None, sid)]
    for rec in GRID.iter_unpack(raw):
        t, bid, ask, sid, bq, aq, valid = rec[0], rec[1], rec[2], rec[3], rec[4], rec[5], rec[11]
        sec = t // 1_000_000_000 - base
        if not 0 <= sec < 86400:
            continue
        sd = nxt if sec >= 22 * 3600 else day
        p = front.get((sid, sd))
        if p is None:
            continue
        if not valid or bid == NULL_PX or ask == NULL_PX:
            mid = None
        elif micro and bq > 0 and aq > 0:
            mid = (bid * aq + ask * bq) / (bq + aq)
        else:
            mid = (bid + ask) / 2
        events[p].append((sec, mid, sid))
    out = {}
    for p, ev in events.items():
        ev.sort()
        x, v = array("d", bytes(8 * 86400)), array("d", bytes(8 * 86400))
        cur, cur_sid, k = None, None, 0
        prev = None
        for s in range(86400):
            while k < len(ev) and ev[k][0] == s:
                _, m, sid = ev[k]
                if sid != cur_sid:
                    prev = None                      # no return across a contract switch
                cur, cur_sid = m, sid
                k += 1
            if cur is not None and prev is not None:
                x[s] = math.log(cur / prev)
                v[s] = 1.0
            prev = cur
        out[p] = (x, v)
    return out


def process_day(args):
    day, path, front, micro = args
    try:
        rets = day_returns(path, day, front, micro)
    except subprocess.CalledProcessError:
        return []
    prods = sorted(rets)
    sq = {p: array("d", map(MUL, rets[p][0], rets[p][0])) for p in prods}
    rows = []
    for s, (a, b) in session_windows(day).items():
        lo, hi = a + 5, b - 5
        for ii, pi in enumerate(prods):
            xi, vi = rets[pi]
            xi_, vi_, qi_ = xi[lo:hi], vi[lo:hi], sq[pi][lo:hi]
            for pj in prods[ii + 1:]:
                xj, vj = rets[pj]
                for k in LAGS:
                    xj_, vj_, qj_ = xj[lo + k:hi + k], vj[lo + k:hi + k], sq[pj][lo + k:hi + k]
                    n = sum(map(MUL, vi_, vj_))
                    if n < 30:
                        continue
                    rows.append((day.isoformat(), s, pi, pj, k, n, sum(map(MUL, xi_, vj_)), sum(map(MUL, vi_, xj_)),
                                 sum(map(MUL, qi_, vj_)), sum(map(MUL, vi_, qj_)), sum(map(MUL, xi_, xj_))))
    return rows


def corr(n, sx, sy, sxx, syy, sxy):
    d = (n * sxx - sx * sx) * (n * syy - sy * sy)
    return (n * sxy - sx * sy) / math.sqrt(d) if d > 0 else float("nan")


def main():
    if len(sys.argv) not in (5, 6, 7) or (len(sys.argv) == 7 and sys.argv[6] not in ("mid", "micro")):
        sys.exit(__doc__)
    cfg_path, front_path, grid_dir, out = sys.argv[1:5]
    procs = int(sys.argv[5]) if len(sys.argv) >= 6 else 8
    micro = len(sys.argv) == 7 and sys.argv[6] == "micro"
    os.makedirs(out, exist_ok=True)
    load_config(cfg_path)
    front = load_front(front_path)
    days = sorted({sd for _, sd in front} | {sd - dt.timedelta(days=1) for _, sd in front})
    jobs = []
    for d in days:
        path = os.path.join(grid_dir, d.strftime("%Y%m%d") + ".grid.zst")
        if os.path.exists(path):
            jobs.append((d, path, front, micro))
    with Pool(procs) as pool:
        results = pool.map(process_day, jobs, chunksize=1)

    pooled = defaultdict(lambda: [0.0] * 6)
    daily_corr = defaultdict(dict)                   # (date, session, i, j) -> {k: corr}
    with open(os.path.join(out, "leadlag_daily.tsv"), "w") as f:
        f.write("date\tsession\tprod_i\tprod_j\tlag_s\tn\tsx\tsy\tsxx\tsyy\tsxy\n")
        for rows in results:
            for r in rows:
                f.write("\t".join(str(v) if not isinstance(v, float) else f"{v:.10g}" for v in r) + "\n")
                day = dt.date.fromisoformat(r[0])
                for per in periods_of(day):
                    acc = pooled[(per, r[1], r[2], r[3], r[4])]
                    for i in range(6):
                        acc[i] += r[5 + i]
                daily_corr[(r[0], r[1], r[2], r[3])][r[4]] = corr(*r[5:11])

    with open(os.path.join(out, "leadlag_summary.tsv"), "w") as f:
        f.write("period\tsession\tprod_i\tprod_j\tlag_s\tn\tcorr\n")
        for key in sorted(pooled):
            acc = pooled[key]
            f.write("\t".join(map(str, key)) + f"\t{acc[0]:.0f}\t{corr(*acc):.6g}\n")

    with open(os.path.join(out, "leaders.tsv"), "w") as f:
        f.write("period\tsession\tprod_i\tprod_j\tcorr0\ti_leads\tj_leads\tss_i\tss_j\tasym2\tllr"
                "\tasym2_day_mean\tasym2_se_days\tz\tn_days\n")
        pairs = sorted({(k[1], k[2], k[3]) for k in pooled})
        pos, neg = range(1, 6), range(-5, 0)
        for per in PERIODS:
            for s, pi, pj in pairs:
                c = {k: corr(*pooled[(per, s, pi, pj, k)]) for k in LAGS if (per, s, pi, pj, k) in pooled}
                if len(c) < len(LAGS) or any(math.isnan(v) for v in c.values()):
                    continue
                lead_i, lead_j = sum(c[k] for k in pos), sum(c[k] for k in neg)
                ss_i, ss_j = sum(c[k] ** 2 for k in pos), sum(c[k] ** 2 for k in neg)
                llr = ss_i / ss_j if ss_j > 0 else float("inf")
                per_day = []
                for (d, ss, a, b), ck in daily_corr.items():
                    if ss == s and a == pi and b == pj and per in periods_of(dt.date.fromisoformat(d)) \
                            and len(ck) == len(LAGS) and not any(math.isnan(v) for v in ck.values()):
                        per_day.append(sum(ck[k] ** 2 for k in pos) - sum(ck[k] ** 2 for k in neg))
                m, se, n = mean_se(per_day)
                z = m / se if se and se > 0 else float("nan")
                f.write(f"{per}\t{s}\t{pi}\t{pj}\t{c[0]:.4f}\t{lead_i:.4f}\t{lead_j:.4f}\t{ss_i:.6f}\t{ss_j:.6f}"
                        f"\t{ss_i - ss_j:.6f}\t{llr:.3f}\t{m:.6f}\t{se:.6f}\t{z:.2f}\t{n}\n")
    print(f"leadlag.py: {len(jobs)} days ({'microprice' if micro else 'mid'}) -> {out}")


if __name__ == "__main__":
    main()
