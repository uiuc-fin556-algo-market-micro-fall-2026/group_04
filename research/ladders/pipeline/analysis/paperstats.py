#!/usr/bin/env python3
"""Statistics for the paper "Who discovers prices on a contract-size ladder?" from pairlab output.

Usage: python3 analysis/paperstats.py --pairs PAIRS.tsv --base DIR [--rth DIR] [--l40 DIR] [--check-days DIR]
                                      --out DIR [--workers N]

  --base  pairlab output of the whole day, L = 20 (stage 7: D, V, U rows)
  --rth   pairlab --window 0830-1500 --vecm-only (US regular hours, Chicago time), same L. The overnight /
          non-RTH statistics are base minus RTH: V/U sums over a window and its complement add up exactly
          (pairlab, --window). D rows likewise (activity and spread controls per part of the day).
  --l40   pairlab --lags 40 --vecm-only (whole day)
  --check-days  pairrep output of the base run: the per-day IS of this script must equal vecm_days.tsv

Ladder-days are selected as in pairrep (select_days on the base D rows: per session date the maturity with the
largest B volume) and the same selection is used for every variant. Estimation per ladder-day and grid uses
pairrep.vecm, so every variant is estimated exactly like the stage-7 report.

Inference added for the paper:
  paired   finer-tick S minus coarser-tick S within an underlying, per session date: mean, iid t, Newey-West
           t (Bartlett, NW_LAG lags, days in calendar order), moving-block bootstrap 95% interval (block
           BLOCK days, BOOT draws, fixed seed) and the share of days with a positive difference
  xsec     ladder-day regressions as pairrep (pooled / underlying FE / FE + log spread ratio) with standard
           errors clustered by session date and Driscoll-Kraay (Bartlett, NW_LAG lags) standard errors
  diff     stacked mid + microprice regression (FE spec, all regressors and FE interacted with a microprice
           dummy), clustered by date: tests whether the tick coefficient differs between mid and microprice
  lou      leave one underlying out: the FE tick coefficient without GC, CL, NG, SI or HG
Outputs: paper_stats.md (small tables), days.tsv (per variant, kind, grid, ladder, date), series.tsv (daily
IS of BTC-MBT and NQ-MNQ).
"""
import argparse
import datetime as dt
import glob
import math
import os
import random
import statistics
import sys
from collections import defaultdict
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pairrep as PR  # noqa: E402

GRIDS = ("1", "10")
KINDS = ("V", "U")
KNAME = {"V": "mid", "U": "microprice"}
NW_LAG = 5
BLOCK = 5
BOOT = 9999
SEED = 556
LOU = ("GC", "CL", "NG", "SI", "HG")
SERIES = ("BTC-MBT", "NQ-MNQ")


# ---------- reading ----------
def read_rows(files, kinds, keep=None):
    """Rows of the given kinds, summed over files by key; keep(kind, key) filters before the values are parsed."""
    out = {k: {} for k in kinds}
    for path in files:
        with open(path) as f:
            for line in f:
                c = line[0]
                if c not in kinds or line[1:2] != "\t":
                    continue
                k = PR.NKEY[c]
                parts = line.rstrip("\n").split("\t", k)
                key = tuple(parts[1:k])
                if keep is not None and not keep(c, key):
                    continue
                vals = [float(v) for v in parts[k].split("\t")]
                d = out[c]
                old = d.get(key)
                if old is None:
                    d[key] = vals
                elif len(old) != len(vals):
                    sys.exit(f"paperstats: row length differs for {c} {key} in {path}")
                else:
                    d[key] = [a + b for a, b in zip(old, vals)]
    return out


def subtract(base, part):
    """base minus part, key by key (keys of base only); a key missing in part is copied."""
    out = {}
    for key, v in base.items():
        w = part.get(key)
        out[key] = list(v) if w is None else [a - b for a, b in zip(v, w)]
    return out


def tsv_files(d):
    fs = sorted(glob.glob(os.path.join(d, "*.tsv")))
    if not fs:
        sys.exit(f"paperstats: no .tsv files in {d}")
    return fs


# ---------- estimation ----------
def _est(job):
    tag, vals, L = job
    return tag, PR.vecm(PR.unpack_v(vals, L), L)


def estimate(rows_by_kind, sel, pairs, workers):
    """{kind: {(sd, pair, grid, L): vals}} -> {(kind, grid, lad, sd): result dict}"""
    name2lad = {}
    for lad, days in sel.items():
        for sd, name in days.items():
            name2lad[(sd, name)] = lad
    jobs = []
    for kind, rows in rows_by_kind.items():
        for (sd, name, grid, L), vals in rows.items():
            lad = name2lad.get((sd, name))
            if lad is None or grid not in GRIDS:
                continue
            jobs.append(((kind, grid, lad, sd), vals, int(L)))
    out = {}
    if workers > 1:
        with Pool(workers) as pool:
            for tag, r in pool.imap_unordered(_est, jobs, chunksize=8):
                if r:
                    out[tag] = r
    else:
        for job in jobs:
            tag, r = _est(job)
            if r:
                out[tag] = r
    return out


# ---------- inference ----------
def nw_var_mean(x, m):
    """Newey-West (Bartlett, m lags) variance of the mean of x (in order)."""
    T = len(x)
    mu = sum(x) / T
    e = [v - mu for v in x]
    s = sum(v * v for v in e) / T
    for lag in range(1, min(m, T - 1) + 1):
        w = 1 - lag / (m + 1)
        s += 2 * w * sum(e[t] * e[t - lag] for t in range(lag, T)) / T
    return s / T


def block_boot(x, block, draws, rng):
    """Moving-block bootstrap of the mean: percentile 95% interval."""
    T = len(x)
    if T < 2 * block:
        return float("nan"), float("nan")
    nb = -(-T // block)
    starts = range(T - block + 1)
    means = []
    for _ in range(draws):
        s = 0.0
        n = 0
        for _ in range(nb):
            i = rng.choice(starts)
            for j in range(i, i + block):
                if n == T:
                    break
                s += x[j]
                n += 1
        means.append(s / T)
    means.sort()
    lo = means[int(0.025 * (draws + 1)) - 1]
    hi = means[int(0.975 * (draws + 1)) - 1]
    return lo, hi


def paired_stats(x, rng):
    """x: list of daily differences in date order."""
    T = len(x)
    if T < 3:
        return None
    m = sum(x) / T
    sd = statistics.stdev(x)
    t_iid = m / (sd / math.sqrt(T)) if sd > 0 else float("nan")
    v = nw_var_mean(x, NW_LAG)
    t_nw = m / math.sqrt(v) if v > 0 else float("nan")
    lo, hi = block_boot(x, BLOCK, BOOT, rng)
    return dict(mean=m, t_iid=t_iid, t_nw=t_nw, lo=lo, hi=hi, pos=sum(1 for v in x if v > 0) / T, T=T)


def ols(X, y):
    k = len(X[0])
    XtX = [[sum(x[i] * x[j] for x in X) for j in range(k)] for i in range(k)]
    inv = PR.solve(XtX, [[float(i == j) for j in range(k)] for i in range(k)])
    if inv is None:
        return None
    Xty = [sum(x[i] * v for x, v in zip(X, y)) for i in range(k)]
    beta = [sum(inv[i][j] * Xty[j] for j in range(k)) for i in range(k)]
    u = [v - sum(b * xi for b, xi in zip(beta, x)) for x, v in zip(X, y)]
    return beta, inv, u


def sandwich(inv, S, c=1.0):
    k = len(inv)
    left = [[sum(inv[i][m] * S[m][j] for m in range(k)) for j in range(k)] for i in range(k)]
    return [math.sqrt(v) if v > 0 else float("nan")
            for v in (sum(left[i][m] * inv[m][i] for m in range(k)) * c for i in range(k))]


def scores_by_date(X, u, dates):
    k = len(X[0])
    order = sorted(set(dates))
    idx = {d: i for i, d in enumerate(order)}
    h = [[0.0] * k for _ in order]
    for x, e, d in zip(X, u, dates):
        hd = h[idx[d]]
        for i in range(k):
            hd[i] += x[i] * e
    return h


def se_cluster(X, u, inv, dates):
    """Clustered by date with the Stata factor G/(G-1) (N-1)/(N-k), as pairrep.ols_cluster."""
    N, k = len(X), len(X[0])
    h = scores_by_date(X, u, dates)
    G = len(h)
    S = [[sum(ht[i] * ht[j] for ht in h) for j in range(k)] for i in range(k)]
    return sandwich(inv, S, G / (G - 1) * (N - 1) / (N - k))


def se_dk(X, u, inv, dates, m):
    """Driscoll-Kraay: Bartlett-weighted autocovariances (m lags) of the per-date score sums."""
    k = len(X[0])
    h = scores_by_date(X, u, dates)
    S = [[sum(ht[i] * ht[j] for ht in h) for j in range(k)] for i in range(k)]
    for lag in range(1, m + 1):
        w = 1 - lag / (m + 1)
        for t in range(lag, len(h)):
            a, b = h[t], h[t - lag]
            for i in range(k):
                ai, bi = a[i], b[i]
                row = S[i]
                for j in range(k):
                    row[j] += w * (ai * b[j] + bi * a[j])
    return sandwich(inv, S)


# ---------- cross-section ----------
def obs_of(pairs, sel, D, est, kind, grid):
    """ladder-day observations (as pairrep.sec_xsec) for one kind and grid."""
    obs = []
    for (k, g, lad, sd), r in est.items():
        if k != kind or g != grid:
            continue
        p = pairs[sel[lad][sd]]
        b, s = D.get((sd, p["sidB"])), D.get((sd, p["sidS"]))
        if not b or not s or b[5] <= 0 or s[5] <= 0:
            continue
        vb, vs = b[5], s[5] / p["ratio"]
        rt = p["tickS"] * p["dispS"] / (p["tickB"] * p["dispB"])
        spb = b[3] / b[2] if b[2] > 0 else 0.0
        sps = s[3] / s[2] * rt if s[2] > 0 else 0.0
        obs.append(dict(sd=sd, lad=lad, und=lad.split("-")[0], isS=r["isS"], csS=r["csS"], lo=r["isS_lo"],
                        hi=r["isS_hi"], share=vs / (vb + vs), ls=math.log(vs / (vb + vs)), lt=math.log(rt),
                        lsp=math.log(sps / spb) if spb > 0 and sps > 0 else float("nan")))
    obs.sort(key=lambda o: (o["lad"], o["sd"]))
    return obs


def design(obs, spec, unds):
    fe = lambda o: [float(o["und"] == u) for u in unds]  # noqa: E731
    if spec == "pooled":
        return [[o["ls"], o["lt"], 1.0] for o in obs]
    if spec == "FE":
        return [[o["ls"], o["lt"]] + fe(o) for o in obs]
    return [[o["ls"], o["lt"], o["lsp"]] + fe(o) for o in obs]


def regress(obs, dep, spec):
    sub = [o for o in obs if o[dep] == o[dep] and (spec != "FE+spread" or o["lsp"] == o["lsp"])]
    if len(sub) < 10:
        return None
    unds = sorted({o["und"] for o in sub})
    X = design(sub, spec, unds)
    y = [o[dep] for o in sub]
    dates = [o["sd"] for o in sub]
    r = ols(X, y)
    if r is None:
        return None
    beta, inv, u = r
    sc = se_cluster(X, u, inv, dates)
    sdk = se_dk(X, u, inv, dates, NW_LAG)
    ybar = sum(y) / len(y)
    sst = sum((v - ybar) ** 2 for v in y)
    r2 = 1 - sum(e * e for e in u) / sst if sst > 0 else float("nan")
    nk = 3 if spec == "FE+spread" else 2
    return dict(beta=beta[:nk], se_cl=sc[:nk], se_dk=sdk[:nk], N=len(sub), G=len(set(dates)),
                L=len({o["lad"] for o in sub}), r2=r2)


def diff_regression(obs_mid, obs_mic):
    """Stacked FE regression, mid and microprice obs of the same ladder-days; returns the microprice-minus-mid
    difference of the share and tick coefficients with date-clustered SE."""
    km = {(o["lad"], o["sd"]): o for o in obs_mid}
    both = [(km[(o["lad"], o["sd"])], o) for o in obs_mic if (o["lad"], o["sd"]) in km]
    if len(both) < 10:
        return None
    unds = sorted({o["und"] for o, _ in both})
    X, y, dates = [], [], []
    for om, ou in both:
        for o, d in ((om, 0.0), (ou, 1.0)):
            base = [o["ls"], o["lt"]] + [float(o["und"] == u) for u in unds]
            X.append(base + [d * v for v in base])
            y.append(o["isS"])
            dates.append(o["sd"])
    r = ols(X, y)
    if r is None:
        return None
    beta, inv, u = r
    sc = se_cluster(X, u, inv, dates)
    k0 = 2 + len(unds)
    return dict(d_share=(beta[k0], sc[k0]), d_tick=(beta[k0 + 1], sc[k0 + 1]), N=len(both))


def paired_series(obs):
    """{(und, finer lad, coarser lad): [(sd, diff isS, diff csS)]} for S legs of one underlying with different
    tick ratios (as pairrep)."""
    by = defaultdict(dict)
    for o in obs:
        by[(o["und"], o["lad"])][o["sd"]] = o
    out = {}
    for und in sorted({u for u, _ in by}):
        lads = sorted(l for u, l in by if u == und)
        for i, l1 in enumerate(lads):
            for l2 in lads[i + 1:]:
                d1, d2 = by[(und, l1)], by[(und, l2)]
                t1 = statistics.fmean(o["lt"] for o in d1.values())
                t2 = statistics.fmean(o["lt"] for o in d2.values())
                if abs(t1 - t2) < 1e-9:
                    continue
                fine, coarse = (l1, l2) if t1 < t2 else (l2, l1)
                df, dc = by[(und, fine)], by[(und, coarse)]
                common = sorted(set(df) & set(dc))
                out[(und, fine, coarse)] = [(sd, df[sd]["isS"] - dc[sd]["isS"], df[sd]["csS"] - dc[sd]["csS"])
                                            for sd in common]
    return out


# ---------- formatting ----------
def f3(x, nd=3):
    return "–" if x is None or x != x else f"{x:.{nd}f}"


def ct(b, se):
    return "–" if se is None or se != se or se <= 0 else f"{b:.3f} ({b / se:.1f})"


def table(head, rows):
    return PR.table(head, rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", required=True)
    ap.add_argument("--base", required=True)
    ap.add_argument("--rth")
    ap.add_argument("--l40")
    ap.add_argument("--check-days")
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--from-date")
    a = ap.parse_args()
    pairs = PR.load_pairs(a.pairs)
    os.makedirs(a.out, exist_ok=True)

    base_files = tsv_files(a.base)
    Dbase = read_rows(base_files, "D")["D"]
    sel = PR.select_days(pairs, Dbase)
    if a.from_date:
        sel = {lad: {sd: n for sd, n in days.items() if sd >= a.from_date} for lad, days in sel.items()}
    want = {(sd, name) for lad, days in sel.items() for sd, name in days.items()}
    keep = lambda c, key: (key[0], key[1]) in want and key[2] in GRIDS  # noqa: E731

    variants = {}
    base = read_rows(base_files, "VU", keep)
    variants["all"] = (Dbase, base)
    if a.rth:
        rf = tsv_files(a.rth)
        rr = read_rows(rf, "DVU", lambda c, key: c == "D" or keep(c, key))
        variants["rth"] = (rr["D"], {k: rr[k] for k in KINDS})
        variants["eth"] = (subtract(Dbase, rr["D"]), {k: subtract(base[k], rr[k]) for k in KINDS})
    if a.l40:
        lf = tsv_files(a.l40)
        variants["l40"] = (Dbase, read_rows(lf, "VU", keep))
    del base

    est = {}
    for v, (_, rows) in variants.items():
        e = estimate(rows, sel, pairs, a.workers)
        est[v] = e
        print(f"paperstats: {v}: {len(e)} estimates", flush=True)

    md = ["# Paper statistics (paperstats)", "",
          f"Variants: {', '.join(variants)}. all = whole day, L = 20 (stage 7); rth = 08:30-15:00 Chicago time; "
          f"eth = all minus rth; l40 = whole day, L = 40. Same ladder-day selection for all. NW / DK: Bartlett, "
          f"{NW_LAG} lags over session dates; bootstrap: moving blocks of {BLOCK} days, {BOOT} draws, seed {SEED}.", ""]

    # check against the stage-7 per-day file
    if a.check_days:
        nchk = nbad = 0
        for fn, kind in (("vecm_days.tsv", "V"), ("vecm_micro_days.tsv", "U")):
            p = os.path.join(a.check_days, fn)
            if not os.path.exists(p):
                continue
            for line in open(p):
                f = line.rstrip("\n").split("\t")
                if f[0] == "ladder" or f[1] not in GRIDS:
                    continue
                r = est["all"].get((kind, f[1], f[0], f[2]))
                nchk += 1
                if r is None or abs(r["isS"] - float(f[5])) > 1e-6 or abs(r["csS"] - float(f[6])) > 1e-6:
                    nbad += 1
        md += [f"Check against {a.check_days}: {nchk} ladder-day estimates compared, {nbad} differ.", ""]
        print(f"paperstats: check {nchk} compared, {nbad} differ", flush=True)

    # per-day file
    with open(os.path.join(a.out, "days.tsv"), "w") as f:
        f.write("variant\tkind\tgrid\tladder\tsd\tisS_lo\tisS_hi\tisS\tcsS\tilsS\tn\n")
        for v, e in est.items():
            for (k, g, lad, sd), r in sorted(e.items()):
                f.write(f"{v}\t{k}\t{g}\t{lad}\t{sd}\t{r['isS_lo']:.6f}\t{r['isS_hi']:.6f}\t{r['isS']:.6f}\t"
                        f"{r['csS']:.6f}\t{r['ilsS']:.6f}\t{r['n']:.0f}\n")

    # 1. ladder means by variant
    lads = sorted(sel)
    head = ["ladder"]
    for v in est:
        for k in KINDS:
            head.append(f"IS {KNAME[k]} {v}")
    head += ["days all", "days rth"] if "rth" in est else ["days all"]
    rows = []
    for lad in lads:
        r = [lad]
        for v, e in est.items():
            for k in KINDS:
                xs = [x["isS"] for (kk, g, l, sd), x in e.items() if kk == k and g == "1" and l == lad]
                r.append(f3(statistics.fmean(xs)) if xs else "–")
        r.append(len([1 for (kk, g, l, sd) in est["all"] if kk == "V" and g == "1" and l == lad]))
        if "rth" in est:
            r.append(len([1 for (kk, g, l, sd) in est["rth"] if kk == "V" and g == "1" and l == lad]))
        rows.append(r)
    md += ["## 1. Mean 1 ms information share of S by ladder and variant", "", table(head, rows), ""]

    # 2. paired differences with NW / bootstrap
    rng = random.Random(SEED)
    head = ["variant", "price", "grid", "underlying", "finer − coarser", "days", "mean", "t iid", "t NW",
            "95% block-bootstrap", "share of days > 0", "CS mean", "CS t NW"]
    rows = []
    for v in est:
        for k in KINDS:
            for g in GRIDS:
                obs = obs_of(pairs, sel, variants[v][0], est[v], k, g)
                for (und, fine, coarse), ser in paired_series(obs).items():
                    x = [d for _, d, _ in ser]
                    c = [d for _, _, d in ser]
                    s = paired_stats(x, rng)
                    if s is None:
                        continue
                    cv = nw_var_mean(c, NW_LAG)
                    cm = sum(c) / len(c)
                    rows.append([v, KNAME[k], g + " ms", und, f"{fine.split('-', 1)[1]} − {coarse.split('-', 1)[1]}",
                                 s["T"], f"{s['mean']:+.3f}", f"{s['t_iid']:.1f}", f"{s['t_nw']:.1f}",
                                 f"[{s['lo']:+.3f}, {s['hi']:+.3f}]", f3(s["pos"], 2), f"{cm:+.3f}",
                                 f"{cm / math.sqrt(cv):.1f}" if cv > 0 else "–"])
    md += ["## 2. Within an underlying: finer-tick S minus coarser-tick S, paired by session date", "",
           table(head, rows), ""]

    # 3. regressions with clustered and Driscoll-Kraay SE
    head = ["variant", "price", "grid", "dependent", "spec", "log share", "(t cl)", "(t DK)", "log tick ratio",
            "(t cl)", "(t DK)", "log spread ratio", "(t cl)", "(t DK)", "N", "days", "ladders", "R2"]
    rows = []
    obs_cache = {}
    for v in est:
        for k in KINDS:
            for g in GRIDS:
                obs = obs_of(pairs, sel, variants[v][0], est[v], k, g)
                obs_cache[(v, k, g)] = obs
                for dep in ("isS", "csS"):
                    for spec in ("pooled", "FE", "FE+spread"):
                        r = regress(obs, dep, spec)
                        if r is None:
                            continue
                        b, sc, sd = r["beta"], r["se_cl"], r["se_dk"]
                        cells = []
                        for i in range(3):
                            if i < len(b):
                                cells += [f"{b[i]:+.3f}", f"{b[i] / sc[i]:.1f}" if sc[i] == sc[i] else "–",
                                          f"{b[i] / sd[i]:.1f}" if sd[i] == sd[i] else "–"]
                            else:
                                cells += ["", "", ""]
                        rows.append([v, KNAME[k], g + " ms", dep, spec] + cells + [r["N"], r["G"], r["L"], f3(r["r2"])])
    md += ["## 3. Ladder-day regressions: date-clustered and Driscoll-Kraay t-statistics", "", table(head, rows), ""]

    # 4. microprice minus mid: stacked regression
    head = ["variant", "grid", "N ladder-days", "Δ log share (micro − mid)", "Δ log tick ratio (micro − mid)"]
    rows = []
    for v in est:
        for g in GRIDS:
            r = diff_regression(obs_cache[(v, "V", g)], obs_cache[(v, "U", g)])
            if r:
                rows.append([v, g + " ms", r["N"], ct(*r["d_share"]), ct(*r["d_tick"])])
    md += ["## 4. Does the tick effect differ between mid and microprice? (stacked FE regression, IS, date-clustered)",
           "", table(head, rows), ""]

    # 5. leave one underlying out (FE, IS, 1 ms, whole day)
    head = ["dropped", "price", "log share", "log tick ratio", "log tick ratio (FE+spread)", "N"]
    rows = []
    for drop in ("none",) + LOU:
        for k in KINDS:
            obs = [o for o in obs_cache[("all", k, "1")] if o["und"] != drop]
            r1 = regress(obs, "isS", "FE")
            r2 = regress(obs, "isS", "FE+spread")
            if r1 is None:
                continue
            rows.append([drop, KNAME[k], ct(r1["beta"][0], r1["se_cl"][0]), ct(r1["beta"][1], r1["se_cl"][1]),
                         ct(r2["beta"][1], r2["se_cl"][1]) if r2 else "–", r1["N"]])
    md += ["## 5. Leave one underlying out: FE regression of 1 ms IS(S), whole day (t clustered by date)", "",
           table(head, rows), ""]

    # 6. Hasbrouck bound width by variant (1 ms)
    head = ["variant", "price", "ladders", "mean width hi − lo", "median width"]
    rows = []
    for v in est:
        for k in KINDS:
            w = [x["isS_hi"] - x["isS_lo"] for (kk, g, l, sd), x in est[v].items() if kk == k and g == "1"]
            if w:
                rows.append([v, KNAME[k], len({l for (kk, g, l, sd) in est[v] if kk == k}), f3(statistics.fmean(w)),
                             f3(statistics.median(w))])
    md += ["## 6. Width of the Hasbrouck bounds, 1 ms", "", table(head, rows), ""]

    # 7. daily series
    with open(os.path.join(a.out, "series.tsv"), "w") as f:
        f.write("ladder\tsd\tvariant\tkind\tgrid\tisS_lo\tisS_hi\tisS\tcsS\n")
        for v in ("all",):
            for (k, g, lad, sd), r in sorted(est[v].items(), key=lambda kv: (kv[0][2], kv[0][3], kv[0][0], kv[0][1])):
                if lad in SERIES and g == "1":
                    f.write(f"{lad}\t{sd}\t{v}\t{k}\t{g}\t{r['isS_lo']:.4f}\t{r['isS_hi']:.4f}\t{r['isS']:.4f}\t"
                            f"{r['csS']:.4f}\n")
    rows = []
    for lad in SERIES:
        for sd in sorted(sel.get(lad, {})):
            m = est["all"].get(("V", "1", lad, sd))
            u = est["all"].get(("U", "1", lad, sd))
            if m or u:
                rows.append([lad, sd, f3(m["isS"]) if m else "–", f3(m["csS"]) if m else "–",
                             f3(u["isS"]) if u else "–", f3(u["csS"]) if u else "–"])
    md += ["## 7. Daily 1 ms IS(S): BTC-MBT and NQ-MNQ (whole day)", "",
           table(["ladder", "session date", "IS mid", "CS mid", "IS micro", "CS micro"], rows), ""]

    with open(os.path.join(a.out, "paper_stats.md"), "w") as f:
        f.write("\n".join(md) + "\n")
    print(f"paperstats: {len(sel)} ladders -> {a.out}/paper_stats.md")


if __name__ == "__main__":
    main()
