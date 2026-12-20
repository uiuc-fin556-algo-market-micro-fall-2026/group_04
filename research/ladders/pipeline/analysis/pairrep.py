#!/usr/bin/env python3
"""Report on pairlab output: price discovery, trade information and linkage across contract sizes.

Usage: python3 analysis/pairrep.py --pairs PAIRS.tsv --out DIR FILE.tsv...

PAIRS.tsv is the pairlab pair file; pair names are LADDER:MATURITY (e.g. GC-MGC:J5). Rows of all files are
added up by key (one UTC-date file holds two session dates). For each ladder and session date the maturity
with the largest B volume is used; session dates on weekends, with less than 4 h of valid B quotes, or without
S volume are dropped.

Statistics (prices in ticks of B, the larger contract):
  desc      volume, notional share, time-weighted spread and depth per leg
  vecm      Hasbrouck information share bounds (both Cholesky orderings), Gonzalo-Granger component share and
            information leadership share (Yan and Zivot 2010, Putnins 2013) of S, from a VECM with L lags on a
            1 ms, 10 ms, 100 ms and 1 s grid, estimated per session date; mean and median over days
  impact    aggressor events by leg and notional bucket (B contracts): mean move of B's and S's mid after the
            event (signed by aggressor side), day-clustered standard errors; B-move of S trades minus B-move
            of B trades in the same bucket, paired by day
  catchup   S aggressor events split by the basis before the event (moving S toward B / neutral / away)
  response  mid changes of each leg: pass-through to the other leg's mid at 1 ms ... 300 s (sum of signed
            other-leg moves / sum of own absolute changes) and the share of changes that close a basis gap
  cross     crossed quotes across the pair: episodes per day, duration, size
  orders    with --mbo-dir (mbostat rows): new-order and aggressor-order sizes per leg, a size-based clientele proxy
  xsec      ladder-day regressions of S's IS / CS (1 ms, 10 ms grids) on log notional share and log tick ratio
  micro     with pairlab U rows: vecm and xsec again with the microprice (bid + spread * bq / (bq + aq)) for the mid
Periods: IS = session dates <= 2025-03-07, OOS >= 2025-03-10, stress = 2025-04-03 .. 2025-04-11 (tariff week).
"""
import argparse
import datetime as dt
import math
import os
import statistics
import sys
from collections import defaultdict

NH = 8
HZ = ["0", "1ms", "10ms", "100ms", "1s", "10s", "60s", "300s"]
EQ = ["<0.2", "0.2-0.5", "0.5-1", "1-2", "2-5", "5-10", "10-25", ">=25"]
DUR = ["<1us", "1-10us", "10-100us", "0.1-1ms", "1-10ms", "10-100ms", "0.1-1s", "1-10s", ">=10s"]
IS_END = dt.date(2025, 3, 7)
OOS_START = dt.date(2025, 3, 10)
STRESS = (dt.date(2025, 4, 3), dt.date(2025, 4, 11))
NKEY = {"N": 3, "D": 3, "W": 7, "M": 6, "X": 4, "V": 5, "U": 5}


def load_pairs(path):
    pairs = {}
    for line in open(path):
        f = line.split()
        if not f or f[0].startswith("#") or len(f) < 8:
            continue
        name = f[0]
        ladder, _, mat = name.partition(":")
        pairs[name] = dict(name=name, ladder=ladder, mat=mat, sidB=f[1], sidS=f[2], ratio=float(f[3]),
                           tickB=float(f[4]), dispB=float(f[5]), tickS=float(f[6]), dispS=float(f[7]))
    return pairs


def read_rows(files):
    rows = {k: {} for k in NKEY}
    for path in files:
        for line in open(path):
            f = line.rstrip("\n").split("\t")
            k = NKEY.get(f[0])
            if k is None:
                continue
            key = tuple(f[1:k])
            vals = [float(v) for v in f[k:]]
            d = rows[f[0]]
            if f[0] == "N" or key not in d:
                d[key] = vals
            else:
                old = d[key]
                if len(old) != len(vals):
                    sys.exit(f"pairrep: row length differs for {f[0]} {key}")
                d[key] = [a + b for a, b in zip(old, vals)]
    return rows


def period(sd):
    d = dt.date.fromisoformat(sd)
    return "IS" if d <= IS_END else "OOS" if d >= OOS_START else "gap"


def is_stress(sd):
    d = dt.date.fromisoformat(sd)
    return STRESS[0] <= d <= STRESS[1]


def select_days(pairs, D):
    """ladder -> {sd: pair name}: per session date the maturity with the largest B volume."""
    sds = sorted({k[0] for k in D})
    out = defaultdict(dict)
    ladders = defaultdict(list)
    for p in pairs.values():
        ladders[p["ladder"]].append(p)
    for lad, ps in ladders.items():
        for sd in sds:
            if dt.date.fromisoformat(sd).weekday() >= 5:
                continue
            best = None
            for p in ps:
                b = D.get((sd, p["sidB"]))
                if b and (best is None or b[5] > best[0]):
                    best = (b[5], p)
            if best is None:
                continue
            p = best[1]
            b, s = D.get((sd, p["sidB"])), D.get((sd, p["sidS"]))
            if b[2] < 4 * 3600 or not s or s[5] <= 0:
                continue
            out[lad][sd] = p["name"]
    return out


# ---------- linear algebra ----------
def solve(A, B):
    """Solve A X = B (A n x n, B n x m) by Gaussian elimination with partial pivoting; None if singular."""
    n, m = len(A), len(B[0])
    M = [list(A[i]) + list(B[i]) for i in range(n)]
    scale = max(abs(A[i][i]) for i in range(n)) or 1.0
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[p][c]) <= 1e-12 * scale:
            return None
        M[c], M[p] = M[p], M[c]
        piv = M[c][c]
        for r in range(c + 1, n):
            f = M[r][c] / piv
            if f:
                row, top = M[r], M[c]
                for j in range(c, n + m):
                    row[j] -= f * top[j]
    X = [[0.0] * m for _ in range(n)]
    for c in range(n - 1, -1, -1):
        for j in range(m):
            s = M[c][n + j] - sum(M[c][k] * X[k][j] for k in range(c + 1, n))
            X[c][j] = s / M[c][c]
    return X


def unpack_v(vals, L):
    P = 2 + 2 * L
    n, nz, sz, sz2, chgB, chgS = vals[:6]
    k = 6
    XX = [[0.0] * P for _ in range(P)]
    for i in range(P):
        for j in range(i, P):
            XX[i][j] = XX[j][i] = vals[k]
            k += 1
    XY = [[vals[k + 2 * i], vals[k + 2 * i + 1]] for i in range(P)]
    k += 2 * P
    YY = vals[k:k + 3]
    return dict(P=P, n=n, nz=nz, sz=sz, sz2=sz2, chgB=chgB, chgS=chgS, XX=XX, XY=XY, YY=YY)


def vecm(v, L):
    """Information shares from VECM sufficient statistics (unpack_v). None if not estimable."""
    P, n = v["P"], v["n"]
    if n < 20 * P or v["chgB"] < 2 * P or v["chgS"] < 2 * P:
        return None
    beta = solve(v["XX"], v["XY"])
    if beta is None:
        return None
    XY, YY = v["XY"], v["YY"]
    bxy = [[sum(beta[i][a] * XY[i][b] for i in range(P)) for b in range(2)] for a in range(2)]
    dof = n - P
    o11 = (YY[0] - bxy[0][0]) / dof
    o22 = (YY[2] - bxy[1][1]) / dof
    o12 = 0.5 * ((YY[1] - bxy[0][1]) + (YY[1] - bxy[1][0])) / dof
    if o11 <= 0 or o22 <= 0 or o11 * o22 - o12 * o12 <= 0:
        return None
    aB, aS = beta[1][0], beta[1][1]
    G = [[1.0, 0.0], [0.0, 1.0]]
    for lag in range(1, L + 1):
        for j in range(2):
            for m in range(2):
                G[j][m] -= beta[2 * lag + m][j]
    perp = (aS, -aB)
    den = sum(perp[j] * (G[j][0] + G[j][1]) for j in range(2))
    if abs(den) < 1e-15 or aS - aB == 0:
        return None
    psi = (perp[0] / den, perp[1] / den)
    var = psi[0] ** 2 * o11 + 2 * psi[0] * psi[1] * o12 + psi[1] ** 2 * o22
    if var <= 0:
        return None
    f11 = math.sqrt(o11)
    f21 = o12 / f11
    isB_first = (psi[0] * f11 + psi[1] * f21) ** 2 / var          # B first: upper bound for B
    g11 = math.sqrt(o22)
    g21 = o12 / g11
    isS_first = (psi[1] * g11 + psi[0] * g21) ** 2 / var          # S first: upper bound for S
    isS_lo, isS_hi = min(1 - isB_first, isS_first), max(1 - isB_first, isS_first)   # order flips if corr < 0
    isS = 0.5 * (isS_lo + isS_hi)
    csS = -aB / (aS - aB)
    ils = float("nan")
    if 0 < isS < 1 and csS not in (0.0, 1.0):
        il = abs((isS / (1 - isS)) * ((1 - csS) / csS))
        ils = il * il / (1 + il * il)
    return dict(isS_lo=isS_lo, isS_hi=isS_hi, isS=isS, csS=csS, ilsS=ils, aB=aB, aS=aS, psiB=psi[0], psiS=psi[1],
                n=n, basis=v["sz"] / v["nz"] if v["nz"] else float("nan"))


# ---------- clustered means ----------
def cmean(days):
    """days: list of (n_d, sum_d). Mean per event and day-clustered standard error."""
    days = [(n, s) for n, s in days if n > 0]
    N = sum(n for n, _ in days)
    if N == 0:
        return None
    m = sum(s for _, s in days) / N
    D = len(days)
    se = math.sqrt(sum((s - m * n) ** 2 for n, s in days) / N ** 2 * D / (D - 1)) if D > 1 else float("nan")
    return m, se, N, D


def paired(diffs):
    diffs = [x for x in diffs if x == x]
    if len(diffs) < 2:
        return None
    m = statistics.fmean(diffs)
    se = statistics.stdev(diffs) / math.sqrt(len(diffs))
    return m, se, len(diffs)


def ols_cluster(X, y, groups):
    """OLS of y on the rows of X with standard errors clustered by group (Stata small-sample factor
    G/(G-1) * (N-1)/(N-k)). Returns (beta, se, N, G, R2) or None if X'X is singular or G < 2."""
    N, k = len(X), len(X[0]) if X else 0
    G = len(set(groups))
    if N <= k or G < 2:
        return None
    XtX = [[sum(x[i] * x[j] for x in X) for j in range(k)] for i in range(k)]
    inv = solve(XtX, [[float(i == j) for j in range(k)] for i in range(k)])
    if inv is None:
        return None
    Xty = [sum(x[i] * v for x, v in zip(X, y)) for i in range(k)]
    beta = [sum(inv[i][j] * Xty[j] for j in range(k)) for i in range(k)]
    u = [v - sum(b * xi for b, xi in zip(beta, x)) for x, v in zip(X, y)]
    score = defaultdict(lambda: [0.0] * k)
    for x, e, g in zip(X, u, groups):
        sg = score[g]
        for i in range(k):
            sg[i] += x[i] * e
    meat = [[sum(sg[i] * sg[j] for sg in score.values()) for j in range(k)] for i in range(k)]
    c = G / (G - 1) * (N - 1) / (N - k)
    left = [[sum(inv[i][m] * meat[m][j] for m in range(k)) for j in range(k)] for i in range(k)]
    var = [sum(left[i][m] * inv[m][i] for m in range(k)) * c for i in range(k)]
    ybar = statistics.fmean(y)
    sst = sum((v - ybar) ** 2 for v in y)
    r2 = 1 - sum(e * e for e in u) / sst if sst > 0 else float("nan")
    return beta, [math.sqrt(v) if v > 0 else float("nan") for v in var], N, G, r2


def sec_xsec(pairs, sel, D, vtsv, grids=("1", "10"), tag=""):
    """Cross-section of ladder-days: S's information share (IS mid, CS) on log S notional share and log tick
    ratio (tick of S in ticks of B), pooled and with underlying fixed effects; SE clustered by session date."""
    obs = []
    for lad, dtm, sd, lo, hi, iss, css, *_ in vtsv:
        if dtm not in grids:
            continue
        p = pairs[sel[lad][sd]]
        b, s = D.get((sd, p["sidB"])), D.get((sd, p["sidS"]))
        if not b or not s or b[5] <= 0 or s[5] <= 0:
            continue
        vb, vs = b[5], s[5] / p["ratio"]
        rt = p["tickS"] * p["dispS"] / (p["tickB"] * p["dispB"])
        # time-weighted spreads: spread_s / valid_s in own ticks; S converted to ticks of B
        spb = b[3] / b[2] if b[2] > 0 else 0.0
        sps = s[3] / s[2] * rt if s[2] > 0 else 0.0
        obs.append(dict(grid=dtm, sd=sd, lad=lad, und=lad.split("-")[0], isS=iss, csS=css,
                        ls=math.log(vs / (vb + vs)), lt=math.log(rt),
                        lsp=math.log(sps / spb) if spb > 0 and sps > 0 else float("nan")))
    head = ["grid", "dependent", "spec", "log S notional share", "log tick ratio (S/B)", "log spread ratio (S/B)",
            "N ladder-days", "days", "ladders", "R2"]
    rows = []
    for grid in grids:
        sub = [o for o in obs if o["grid"] == grid]
        if not sub:
            continue
        unds = sorted({o["und"] for o in sub})
        for dep in ("isS", "csS"):
            sub2 = [o for o in sub if o[dep] == o[dep]]
            if not sub2:
                continue
            y = [o[dep] for o in sub2]
            g = [o["sd"] for o in sub2]
            nl = len({o["lad"] for o in sub2})
            for spec in ("pooled", "underlying FE", "underlying FE + spread"):
                sub3 = sub2 if spec != "underlying FE + spread" else [o for o in sub2 if o["lsp"] == o["lsp"]]
                y = [o[dep] for o in sub3]
                g = [o["sd"] for o in sub3]
                fe = lambda o: [float(o["und"] == u) for u in unds]  # noqa: E731
                if spec == "pooled":
                    X = [[o["ls"], o["lt"], 1.0] for o in sub3]
                elif spec == "underlying FE":
                    X = [[o["ls"], o["lt"]] + fe(o) for o in sub3]
                else:
                    X = [[o["ls"], o["lt"], o["lsp"]] + fe(o) for o in sub3]
                r = ols_cluster(X, y, g) if sub3 else None
                if r is None:
                    rows.append([grid + " ms" + tag, dep, spec, "–", "–", "–", len(y), len(set(g)), nl, "–"])
                    continue
                beta, se, N, G, r2 = r
                sp = fmt_t((beta[2], se[2])) if spec == "underlying FE + spread" else ""
                rows.append([grid + " ms" + tag, dep, spec, fmt_t((beta[0], se[0])), fmt_t((beta[1], se[1])), sp, N, G,
                             nl, fmt(r2)])
    # within an underlying: S with the finer tick minus S with the coarser tick, paired by session date
    head2 = ["grid", "underlying", "finer-tick S", "coarser-tick S", "tick ratios", "notional shares",
             "IS(S) finer - coarser", "CS(S) finer - coarser", "days"]
    rows2 = []
    for grid in grids:
        by = defaultdict(dict)
        for o in obs:
            if o["grid"] == grid:
                by[(o["und"], o["lad"])][o["sd"]] = o
        for und in sorted({u for u, _ in by}):
            lads = sorted(l for u, l in by if u == und)
            for i, l1 in enumerate(lads):
                for l2 in lads[i + 1:]:
                    d1, d2 = by[(und, l1)], by[(und, l2)]
                    t1, t2 = statistics.fmean(o["lt"] for o in d1.values()), statistics.fmean(o["lt"] for o in d2.values())
                    if abs(t1 - t2) < 1e-9:
                        continue
                    fine, coarse = (l1, l2) if t1 < t2 else (l2, l1)
                    df, dc = by[(und, fine)], by[(und, coarse)]
                    common = sorted(set(df) & set(dc))
                    pi = paired([df[sd]["isS"] - dc[sd]["isS"] for sd in common])
                    pc = paired([df[sd]["csS"] - dc[sd]["csS"] for sd in common])
                    sh = lambda d: statistics.fmean(math.exp(o["ls"]) for o in d.values())  # noqa: E731
                    rt = lambda d: math.exp(statistics.fmean(o["lt"] for o in d.values()))  # noqa: E731
                    rows2.append([grid + " ms" + tag, und, fine.split("-", 1)[1], coarse.split("-", 1)[1],
                                  f"{rt(df):g} / {rt(dc):g}", f"{sh(df):.3f} / {sh(dc):.3f}",
                                  fmt_t(pi), fmt_t(pc), len(common)])
    return head, rows, head2, rows2


def fmt(x, nd=3):
    if x is None or (isinstance(x, float) and x != x):
        return "–"
    if isinstance(x, float):
        return f"{x:.{nd}f}"
    return str(x)


def fmt_t(r, nd=3):
    if r is None:
        return "–"
    m, se = r[0], r[1]
    t = m / se if se and se == se and se > 0 else float("nan")
    return f"{m:.{nd}f} ({t:.1f})" if t == t else f"{m:.{nd}f}"


def table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def write_tsv(path, head, rows):
    with open(path, "w") as f:
        f.write("\t".join(head) + "\n")
        for r in rows:
            f.write("\t".join(fmt(c, 6) if isinstance(c, float) else str(c) for c in r) + "\n")


# ---------- sections ----------
def sec_desc(pairs, sel, D, W):
    head = ["ladder", "days", "ratio", "tick S/B", "vol B/day", "vol S/day", "S notional share", "spread B (ticks)",
            "spread S (own ticks)", "spread S (B ticks)", "depth B", "depth S (B eq)", "mid chg/h B", "mid chg/h S"]
    rows = []
    for lad in sorted(sel):
        days = sel[lad]
        acc = defaultdict(float)
        for sd, name in days.items():
            p = pairs[name]
            b, s = D[(sd, p["sidB"])], D[(sd, p["sidS"])]
            for i, v in enumerate(b):
                acc["b%d" % i] += v
            for i, v in enumerate(s):
                acc["s%d" % i] += v
        p = pairs[next(iter(days.values()))]
        nd = len(days)
        r = p["ratio"]
        rt = p["tickS"] * p["dispS"] / (p["tickB"] * p["dispB"])
        vb, vs = acc["b5"] / nd, acc["s5"] / nd
        share = vs / r / (vb + vs / r) if vb + vs else float("nan")
        spb = acc["b3"] / acc["b2"] if acc["b2"] else float("nan")
        sps = acc["s3"] / acc["s2"] if acc["s2"] else float("nan")
        rows.append([lad, nd, f"{r:g}", f"{rt:g}", f"{vb:,.0f}", f"{vs:,.0f}", fmt(share), fmt(spb, 2), fmt(sps, 2),
                     fmt(sps * rt, 2), fmt(acc["b4"] / acc["b2"] if acc["b2"] else None, 1),
                     fmt(acc["s4"] / acc["s2"] / r if acc["s2"] else None, 2),
                     fmt(acc["b1"] / (acc["b2"] / 3600) if acc["b2"] else None, 0),
                     fmt(acc["s1"] / (acc["s2"] / 3600) if acc["s2"] else None, 0)])
    return head, rows


def sec_vecm(pairs, sel, V, tag=""):
    per_day = []
    for lad in sorted(sel):
        for sd, name in sorted(sel[lad].items()):
            for key, vals in V.items():
                if key[0] != sd or key[1] != name:
                    continue
                dtm, L = key[2], int(key[3])
                r = vecm(unpack_v(vals, L), L)
                if r:
                    per_day.append((lad, dtm, sd, r))
    head = ["ladder", "grid", "days", "IS(S) lo", "IS(S) hi", "IS(S) mid mean", "IS(S) mid median", "CS(S) median",
            "ILS(S) median", "IS(S) mid IS-period", "IS(S) mid OOS", "IS(S) mid stress", "basis mean (B ticks)"]
    rows = []
    groups = defaultdict(list)
    for lad, dtm, sd, r in per_day:
        groups[(lad, dtm)].append((sd, r))
    for (lad, dtm), lst in sorted(groups.items(), key=lambda kv: (kv[0][0], int(kv[0][1]))):
        rs = [r for _, r in lst]
        med = lambda k: statistics.median([r[k] for r in rs if r[k] == r[k]]) if any(r[k] == r[k] for r in rs) else None  # noqa: E731
        sub = lambda f: [r["isS"] for sd, r in lst if f(sd)]  # noqa: E731
        mean_or = lambda xs: statistics.fmean(xs) if xs else None  # noqa: E731
        rows.append([lad, dtm + " ms" + tag, len(rs), fmt(statistics.fmean(r["isS_lo"] for r in rs)),
                     fmt(statistics.fmean(r["isS_hi"] for r in rs)), fmt(statistics.fmean(r["isS"] for r in rs)),
                     fmt(med("isS")), fmt(med("csS")), fmt(med("ilsS")),
                     fmt(mean_or(sub(lambda sd: period(sd) == "IS"))), fmt(mean_or(sub(lambda sd: period(sd) == "OOS"))),
                     fmt(mean_or(sub(is_stress))), fmt(statistics.fmean(r["basis"] for r in rs), 2)])
    tsv = [(lad, dtm, sd, r["isS_lo"], r["isS_hi"], r["isS"], r["csS"], r["ilsS"], r["aB"], r["aS"], r["psiB"],
            r["psiS"], r["n"], r["basis"]) for lad, dtm, sd, r in per_day]
    return head, rows, tsv


def cell_sum(cells, j, h):
    """(n, sum) of statistic j at horizon h over a list of W/M vectors."""
    n = sum(c[0] for c in cells)
    s = sum(c[2 + 5 * h + j] for c in cells)
    return n, s


def impact_days(sel, W, lad, leg, eb=None, gb=None, cls=None):
    """{sd: [vectors]} of W cells for the selected pair of each session date."""
    out = defaultdict(list)
    for key, v in W.items():
        sd, name, lg, c, e, g = key
        if sel[lad].get(sd) != name or int(lg) != leg:
            continue
        if eb is not None and int(e) not in eb:
            continue
        if gb is not None and int(g) not in gb:
            continue
        if cls is not None and int(c) not in cls:
            continue
        out[sd].append(v)
    return out


def bmove(cells_by_day, leg, h, pick=None):
    """day-clustered mean of B's mid move (leg 0: own, leg 1: other) or S's (pick='S')."""
    j = (0 if leg == 0 else 2) if pick != "S" else (2 if leg == 0 else 0)
    return cmean([cell_sum(cs, j, h) for cs in cells_by_day.values()])


def sec_impact(sel, W):
    head = ["ladder", "notional (B eq)", "n B trades", "n S trades", "B-move 0, B trade", "B-move 0, S trade",
            "B-move 60s, B trade", "B-move 60s, S trade", "S - B at 60s (paired)", "S own 0, S trade",
            "S own 60s, S trade"]
    rows, tsv = [], []
    for lad in sorted(sel):
        for eb in range(len(EQ)):
            db = impact_days(sel, W, lad, 0, eb=[eb])
            ds = impact_days(sel, W, lad, 1, eb=[eb])
            if not db and not ds:
                continue
            nb = sum(c[0] for cs in db.values() for c in cs)
            ns = sum(c[0] for cs in ds.values() for c in cs)
            if nb < 100 and ns < 100:
                continue
            b0, s0 = bmove(db, 0, 0), bmove(ds, 1, 0)
            b60, s60 = bmove(db, 0, 6), bmove(ds, 1, 6)
            diffs = []
            for sd in set(db) & set(ds):
                x, y = cell_sum(db[sd], 0, 6), cell_sum(ds[sd], 2, 6)
                if x[0] and y[0]:
                    diffs.append(y[1] / y[0] - x[1] / x[0])
            pd = paired(diffs)
            so0, so60 = bmove(ds, 1, 0, "S"), bmove(ds, 1, 6, "S")
            rows.append([lad, EQ[eb], f"{nb:,.0f}", f"{ns:,.0f}", fmt_t(b0), fmt_t(s0), fmt_t(b60), fmt_t(s60),
                         fmt_t(pd), fmt_t(so0), fmt_t(so60)])
            for leg, dd in ((0, db), (1, ds)):
                for h in range(NH):
                    for pick in ("B", "S"):
                        r = bmove(dd, leg, h, pick)
                        if r:
                            tsv.append((lad, EQ[eb], "BS"[leg], HZ[h], pick, r[0], r[1], r[2], r[3]))
    return head, rows, tsv


def sec_catchup(sel, W):
    head = ["ladder", "S trades: away", "neutral", "toward B", "B-move 60s: away", "B-move 60s: neutral",
            "B-move 60s: toward", "S own 60s: away", "S own 60s: neutral", "S own 60s: toward",
            "sweeps (3+ levels) B-move 60s: B trade", "sweeps: S trade"]
    rows = []
    for lad in sorted(sel):
        r = [lad]
        res = []
        for gb in range(3):
            d = impact_days(sel, W, lad, 1, gb=[gb])
            n = sum(c[0] for cs in d.values() for c in cs)
            res.append((n, bmove(d, 1, 6), bmove(d, 1, 6, "S")))
        tot = sum(x[0] for x in res) or 1
        r += [f"{x[0]:,.0f} ({x[0] / tot:.0%})" for x in res]
        r += [fmt_t(x[1]) for x in res] + [fmt_t(x[2]) for x in res]
        r.append(fmt_t(bmove(impact_days(sel, W, lad, 0, cls=[3]), 0, 6)))
        r.append(fmt_t(bmove(impact_days(sel, W, lad, 1, cls=[3]), 1, 6)))
        rows.append(r)
    return head, rows


def sec_response(sel, M):
    hs = [1, 2, 3, 4, 5, 7]
    head = ["ladder", "leg", "mid changes", "traded share", "closes a gap"] + [f"pass-through {HZ[h]}" for h in hs]
    rows, tsv = [], []
    for lad in sorted(sel):
        for leg in (0, 1):
            cells = []
            ntr, ngap = 0.0, 0.0
            for key, v in M.items():
                sd, name, lg, tr, gb = key
                if sel[lad].get(sd) != name or int(lg) != leg:
                    continue
                cells.append((sd, v))
                ntr += v[0] * int(tr)
                ngap += v[0] * (gb == "2")
            n = sum(v[0] for _, v in cells)
            if not n:
                continue
            own0 = sum(v[2] for _, v in cells)
            pt = []
            for h in hs:
                byday = defaultdict(lambda: [0.0, 0.0])
                for sd, v in cells:
                    byday[sd][0] += v[2]
                    byday[sd][1] += v[2 + 5 * h + 2]
                r = cmean([(a, b) for a, b in byday.values()])
                pt.append(r)
                if r:
                    tsv.append((lad, "BS"[leg], HZ[h], r[0], r[1], n, own0))
            rows.append([lad, "BS"[leg], f"{n:,.0f}", fmt(ntr / n), fmt(ngap / n)] + [fmt_t(r) for r in pt])
    return head, rows, tsv


def sec_cross(sel, X):
    head = ["ladder", "dir", "days", "episodes/day", "mean duration ms", "median bin", "share < 1 ms",
            "mean cross (B ticks)", "mean size (B eq)"]
    rows = []
    for lad in sorted(sel):
        nd = len(sel[lad])
        for d in ("0", "1"):
            acc = None
            for sd, name in sel[lad].items():
                v = X.get((sd, name, d))
                if v:
                    acc = v if acc is None else [a + b for a, b in zip(acc, v)]
            if not acc:
                rows.append([lad, "S rich" if d == "0" else "B rich", nd, "0", "–", "–", "–", "–", "–"])
                continue
            n = acc[0]
            hist = acc[5:]
            cum, med = 0, None
            for i, c in enumerate(hist):
                cum += c
                if med is None and cum >= n / 2:
                    med = DUR[i]
            rows.append([lad, "S rich" if d == "0" else "B rich", nd, fmt(n / nd, 1), fmt(acc[1] / n * 1e3, 3), med,
                         fmt(sum(hist[:4]) / n), fmt(acc[2] / n, 2), fmt(acc[4] / n, 2)])
    return head, rows


def read_mbo(d):
    """{(sd, sid): vector} from mbostat O rows (files DIR/*.tsv), added up by key."""
    out = {}
    for name in sorted(os.listdir(d)):
        if not name.endswith(".tsv"):
            continue
        for line in open(os.path.join(d, name)):
            f = line.rstrip("\n").split("\t")
            if f[0] != "O":
                continue
            key, v = (f[1], f[2]), [float(x) for x in f[3:]]
            out[key] = [a + b for a, b in zip(out[key], v)] if key in out else v
    return out


def sec_orders(pairs, sel, O):
    """O vector: n_new sum_new h_new[7] n_del n_upd n_aggr sum_aggr h_aggr[7] n_pass sum_pass n_grp n_bad."""
    head = ["ladder", "leg", "days", "new orders/day", "mean new size", "new = 1 lot", "new <= 2 B contracts",
            "aggressors/day", "mean aggr size", "mean aggr (B eq)", "aggr = 1 lot", "aggr <= 1 B contract",
            "passive fills per aggr", "deletes / new", "groups not split"]
    rows = []
    for lad in sorted(sel):
        for leg in (0, 1):
            acc, nd = None, 0
            ratio = None
            for sd, name in sel[lad].items():
                p = pairs[name]
                ratio = p["ratio"]
                v = O.get((sd, p["sidS"] if leg else p["sidB"]))
                if v:
                    nd += 1
                    acc = v if acc is None else [a + b for a, b in zip(acc, v)]
            if not acc or not acc[0]:
                continue
            eqd = ratio if leg else 1.0
            nn, sn, hn = acc[0], acc[1], acc[2:9]
            nde, na, sa, ha = acc[9], acc[11], acc[12], acc[13:20]
            npas, ng, nb = acc[20], acc[22], acc[23]
            # bins 1, 2, 3-5, 6-10, 11-25, 26-100, 101+: B-eq cut at whole bins only
            upper = [1, 2, 5, 10, 25, 100, float("inf")]
            le_b = sum(h for h, u in zip(ha, upper) if u <= eqd) / na if na else float("nan")
            le2 = sum(h for h, u in zip(hn, upper) if u <= 2 * eqd) / nn
            rows.append([lad, "BS"[leg], nd, f"{nn / nd:,.0f}", fmt(sn / nn, 2), fmt(hn[0] / nn), fmt(le2),
                         f"{na / nd:,.0f}", fmt(sa / na if na else None, 2), fmt(sa / na / eqd if na else None, 3),
                         fmt(ha[0] / na if na else None), fmt(le_b), fmt(npas / na if na else None, 2),
                         fmt(nde / nn), fmt(nb / ng if ng else None)])
    return head, rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--mbo-dir", help="directory of mbostat output (one TSV per date)")
    ap.add_argument("files", nargs="+")
    a = ap.parse_args()
    pairs = load_pairs(a.pairs)
    rows = read_rows(a.files)
    D, W, M, X, V = rows["D"], rows["W"], rows["M"], rows["X"], rows["V"]
    sel = select_days(pairs, D)
    os.makedirs(a.out, exist_ok=True)
    md = ["# Contract-size ladders: price discovery and trade information (pairlab)", "",
          f"Files: {len(a.files)}; ladders: {len(sel)}; IS <= {IS_END}, OOS >= {OOS_START}, stress "
          f"{STRESS[0]}..{STRESS[1]}. Prices in ticks of B (the larger contract); (t) = day-clustered t-statistic.", ""]
    qc = [[k[1], k[0]] + [f"{x:.0f}" for x in v] for k, v in sorted(rows["N"].items())
          if v[2] or v[3] or v[4] or v[5]]
    if qc:
        md += ["## Data checks (raised TransactTimes, skipped duplicate SIDs)", "",
               table(["pair", "date", "nB", "nS", "backB", "backS", "skipB", "skipS"], qc[:40]), ""]
    h, r = sec_desc(pairs, sel, D, W)
    write_tsv(os.path.join(a.out, "desc.tsv"), h, r)
    md += ["## 1. Description (per selected session date)", "", table(h, r), ""]
    h, r, tsv = sec_vecm(pairs, sel, V)
    tsv_v = tsv
    write_tsv(os.path.join(a.out, "vecm_days.tsv"),
              ["ladder", "grid_ms", "sd", "isS_lo", "isS_hi", "isS", "csS", "ilsS", "aB", "aS", "psiB", "psiS", "n",
               "basis"], tsv)
    md += ["## 2. Price discovery share of the smaller contract S (VECM per day)", "", table(h, r), ""]
    h, r, tsv = sec_impact(sel, W)
    write_tsv(os.path.join(a.out, "impact.tsv"), ["ladder", "eq", "trade_leg", "h", "move_of", "mean", "se", "n",
                                                    "days"], tsv)
    md += ["## 3. Aggressor trades: B's mid move by the leg traded, same notional", "", table(h, r), ""]
    h, r = sec_catchup(sel, W)
    md += ["## 4. S aggressor trades by the basis before the trade", "", table(h, r), ""]
    h, r, tsv = sec_response(sel, M)
    write_tsv(os.path.join(a.out, "response.tsv"), ["ladder", "leg", "h", "pass_through", "se", "n", "sum_abs"], tsv)
    md += ["## 5. Mid changes: pass-through to the other leg and gap closing", "", table(h, r), ""]
    h, r = sec_cross(sel, X)
    write_tsv(os.path.join(a.out, "cross.tsv"), h, r)
    md += ["## 6. Crossed quotes across the pair", "", table(h, r), ""]
    h, r, h2, r2 = sec_xsec(pairs, sel, D, tsv_v)
    write_tsv(os.path.join(a.out, "xsec.tsv"), h, r)
    write_tsv(os.path.join(a.out, "xsec_paired.tsv"), h2, r2)
    md += ["## 8. Cross-section: S's price-discovery share, notional share and relative tick size", "",
           "Ladder-day observations (selected maturity); coefficient (t) with standard errors clustered by session "
           "date; FE = one dummy per underlying (identifies the tick ratio from GC, CL, NG, SI, HG). Spread ratio = "
           "time-weighted spread of S over that of B, both in ticks of B (endogenous; shown as a decomposition).", "",
           table(h, r), "", "Within an underlying (same B): S with the finer tick minus S with the coarser tick, "
           "paired by session date; mean (t).", "", table(h2, r2), ""]
    if a.mbo_dir:
        h, r = sec_orders(pairs, sel, read_mbo(a.mbo_dir))
        write_tsv(os.path.join(a.out, "orders.tsv"), h, r)
        md += ["## 7. Order sizes by leg (MBO): new orders and aggressor orders", "",
               "Sizes in contracts of the leg; B eq = in contracts of B. Bins are whole size classes, so "
               "'<= 1 B contract' for a 1/10 contract counts aggressors of 1-10 lots.", "", table(h, r), ""]
    if rows["U"]:
        h, r, tsv = sec_vecm(pairs, sel, rows["U"], " micro")
        write_tsv(os.path.join(a.out, "vecm_micro_days.tsv"),
                  ["ladder", "grid_ms", "sd", "isS_lo", "isS_hi", "isS", "csS", "ilsS", "aB", "aS", "psiB", "psiS",
                   "n", "basis"], tsv)
        hx, rx, hp, rp = sec_xsec(pairs, sel, D, tsv, tag=" micro")
        write_tsv(os.path.join(a.out, "xsec_micro.tsv"), hx, rx)
        write_tsv(os.path.join(a.out, "xsec_micro_paired.tsv"), hp, rp)
        md += ["## 9. Robustness: microprice instead of mid", "",
               "Same VECM and regressions as sections 2 and 8 with p = bid + (ask - bid) * bq / (bq + aq) (sizes at the "
               "touch) on the 1 ms and 10 ms grids. A coarse tick makes the mid sticky by construction; the "
               "microprice also moves with the queues inside the spread.", "", table(h, r), "", table(hx, rx), "",
               "Within an underlying, finer-tick S minus coarser-tick S, paired by session date; mean (t).", "",
               table(hp, rp), ""]
    with open(os.path.join(a.out, "summary.md"), "w") as f:
        f.write("\n".join(md) + "\n")
    print(f"pairrep: {len(sel)} ladders, {sum(len(v) for v in sel.values())} ladder-days -> {a.out}/summary.md")


if __name__ == "__main__":
    main()
