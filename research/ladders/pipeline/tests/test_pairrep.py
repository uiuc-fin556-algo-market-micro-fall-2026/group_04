#!/usr/bin/env python3
"""Tests of analysis/pairrep.py: information shares on simulated VECMs with known answers, the day-clustered mean,
and an end-to-end run on pairlab output of random streams (needs build/pairlab and zstd).

Run: python3 tests/test_pairrep.py
"""
import math
import os
import random
import statistics
import subprocess
import sys
import tempfile
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "analysis"))
sys.path.insert(0, HERE)
import pairrep  # noqa: E402
import test_pairlab as tp  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    if not ok:
        print(f"FAIL {name} {detail}")
        FAILS.append(name)


def simulate(n, L, aB, aS, gB, gS, sB=1.0, sS=1.0, seed=1):
    """pairlab V vector for dp_t = a z_{t-1} + sum_l G_l dp_{t-l} + e, z = pB - pS (gB, gS: lists of 2-vectors per lag,
    coefficients of (dpB, dpS) lags in the B and S equations)."""
    rng = random.Random(seed)
    P = 2 + 2 * L
    pB, pS = [0.0] * (L + 2), [0.0] * (L + 2)
    XX = [[0.0] * P for _ in range(P)]
    XY = [[0.0, 0.0] for _ in range(P)]
    YY = [0.0, 0.0, 0.0]
    cnt = 0
    for t in range(n + 50):
        k = len(pB)
        z = pB[k - 1] - pS[k - 1]
        lags = []
        for lag in range(1, L + 1):
            lags += [pB[k - lag] - pB[k - lag - 1], pS[k - lag] - pS[k - lag - 1]]
        dB = aB * z + sum(gB[l][m] * lags[2 * l + m] for l in range(L) for m in range(2)) + rng.gauss(0, sB)
        dS = aS * z + sum(gS[l][m] * lags[2 * l + m] for l in range(L) for m in range(2)) + rng.gauss(0, sS)
        pB.append(pB[-1] + dB)
        pS.append(pS[-1] + dS)
        if t < 50:
            continue
        x = [1.0, z] + lags
        cnt += 1
        for i in range(P):
            for j in range(i, P):
                XX[i][j] += x[i] * x[j]
            XY[i][0] += x[i] * dB
            XY[i][1] += x[i] * dS
        YY[0] += dB * dB
        YY[1] += dB * dS
        YY[2] += dS * dS
    vals = [cnt, cnt, 0.0, 0.0, cnt, cnt]
    vals += [XX[i][j] for i in range(P) for j in range(i, P)]
    vals += [v for i in range(P) for v in XY[i]]
    vals += YY
    return vals


def vecm_cases():
    z1 = [[0.0, 0.0]]
    r = pairrep.vecm(pairrep.unpack_v(simulate(60000, 1, 0.0, 0.3, z1, z1), 1), 1)
    check("S follows B: IS(S) bounds ~ 0", abs(r["isS_lo"]) < 0.03 and abs(r["isS_hi"]) < 0.03, r)
    check("S follows B: CS(S) ~ 0", abs(r["csS"]) < 0.05, r)
    r = pairrep.vecm(pairrep.unpack_v(simulate(60000, 1, -0.3, 0.0, z1, z1, seed=2), 1), 1)
    check("B follows S: IS(S) ~ 1", r["isS_lo"] > 0.97 and r["isS_hi"] < 1.03, r)
    check("B follows S: CS(S) ~ 1", abs(r["csS"] - 1) < 0.05, r)
    r = pairrep.vecm(pairrep.unpack_v(simulate(60000, 1, -0.25, 0.25, z1, z1, seed=3), 1), 1)
    check("symmetric: IS(S) ~ 0.5", abs(r["isS"] - 0.5) < 0.03 and r["isS_hi"] - r["isS_lo"] < 0.03, r)
    check("symmetric: CS(S), ILS(S) ~ 0.5", abs(r["csS"] - 0.5) < 0.05 and abs(r["ilsS"] - 0.5) < 0.1, r)
    # B's own lag 0.2: long-run impact of a B shock 1 / (1 - 0.2) = 1.25
    r = pairrep.vecm(pairrep.unpack_v(simulate(80000, 2, 0.0, 0.5, [[0.2, 0.0], [0.0, 0.0]], [[0.0, 0.0], [0.0, 0.0]],
                                               seed=4), 2), 2)
    check("lagged B: psi(B) ~ 1.25", abs(r["psiB"] - 1.25) < 0.05 and abs(r["psiS"]) < 0.05, r)
    # correlated shocks widen the bounds: B leads (aB = 0), corr 0.5 -> IS(S) in [0, 0]; S leads half
    r = pairrep.vecm(pairrep.unpack_v(simulate(60000, 1, -0.2, 0.2, z1, z1, sB=1.0, sS=2.0, seed=5), 1), 1)
    # psi ~ (0.5, 0.5), Omega = diag(1, 4): IS(S) = 4 / 5
    check("unequal variances: IS(S) ~ 0.8", abs(r["isS"] - 0.8) < 0.03, r)


def cmean_case():
    m, se, N, D = pairrep.cmean([(2, 4.0), (2, 0.0), (0, 5.0)])
    check("cmean mean", abs(m - 1.0) < 1e-12, (m, se))
    # day residuals: 4 - 2 = 2, 0 - 2 = -2 -> var = (4 + 4) / 16 * 2 = 1
    check("cmean se", abs(se - 1.0) < 1e-12 and N == 4 and D == 2, (m, se, N, D))


def ols_case():
    rng = random.Random(11)
    # intercept only: the day-clustered mean of cmean (one observation per event, events grouped by day)
    days = [[rng.gauss(0.3, 1) for _ in range(rng.randint(1, 6))] for _ in range(9)]
    X = [[1.0] for d in days for _ in d]
    y = [v for d in days for v in d]
    g = [i for i, d in enumerate(days) for _ in d]
    beta, se, N, G, _ = pairrep.ols_cluster(X, y, g)
    m, cse, _, _ = pairrep.cmean([(len(d), sum(d)) for d in days])
    check("ols intercept = cmean", abs(beta[0] - m) < 1e-12 and abs(se[0] - cse) < 1e-12, (beta, se, m, cse))
    # noiseless: exact coefficients
    X = [[1.0, rng.gauss(0, 1), rng.gauss(0, 1)] for _ in range(50)]
    y = [0.1 + 0.2 * x[1] - 0.3 * x[2] for x in X]
    beta = pairrep.ols_cluster(X, y, [i % 7 for i in range(50)])[0]
    check("ols exact", all(abs(b - w) < 1e-10 for b, w in zip(beta, (0.1, 0.2, -0.3))), beta)
    # simple regression: slope SE from the closed form c * sum_g (sum_i xd_i u_i)^2 / (sum xd^2)^2
    xs = [rng.gauss(0, 1) for _ in range(40)]
    ys = [1 + 0.5 * x + rng.gauss(0, 1) for x in xs]
    gs = [i % 8 for i in range(40)]
    beta, se, N, G, r2 = pairrep.ols_cluster([[1.0, x] for x in xs], ys, gs)
    xm, ym = sum(xs) / 40, sum(ys) / 40
    sxx = sum((x - xm) ** 2 for x in xs)
    b = sum((x - xm) * (v - ym) for x, v in zip(xs, ys)) / sxx
    a = ym - b * xm
    u = [v - a - b * x for x, v in zip(xs, ys)]
    sg = defaultdict(float)
    for x, e, k in zip(xs, u, gs):
        sg[k] += (x - xm) * e
    c = 8 / 7 * 39 / 38
    want = math.sqrt(c * sum(v * v for v in sg.values()) / sxx ** 2)
    check("ols slope", abs(beta[1] - b) < 1e-12, (beta, b))
    check("ols clustered slope se", abs(se[1] - want) < 1e-12, (se, want))
    r2w = 1 - sum(e * e for e in u) / sum((v - ym) ** 2 for v in ys)
    check("ols r2", abs(r2 - r2w) < 1e-12, (r2, r2w))
    check("ols singular", pairrep.ols_cluster([[1.0, 2.0], [1.0, 2.0], [1.0, 2.0]], [1.0, 2.0, 3.0], [0, 1, 2]) is None)
    check("ols one cluster", pairrep.ols_cluster([[1.0], [1.0], [1.0]], [1.0, 2.0, 3.0], [0, 0, 0]) is None)


def xsec_case():
    """sec_xsec on synthetic ladder-days: IS = a_U + 0.05 log share - 0.1 log tick + 0.03 log spread ratio."""
    rng = random.Random(5)
    pairs = {}
    spec = [("U-a:H5", "1", "2", 10, 1.0), ("U-b:H5", "1", "3", 2, 2.5), ("V-a:H5", "4", "5", 10, 1.0)]
    for name, sb, ss, ratio, rt in spec:
        pairs[name] = dict(name=name, ladder=name.split(":")[0], sidB=sb, sidS=ss, ratio=float(ratio), tickB=1.0,
                           dispB=1.0, tickS=rt, dispS=1.0)
    alpha = {"U": 0.3, "V": 0.45}
    D, sel, vtsv, truth = {}, defaultdict(dict), [], {}
    for k in range(12):
        sd = f"2025-02-{k + 3:02d}"
        bspread = {"1": rng.uniform(1, 3), "4": rng.uniform(1, 3)}      # one B per underlying
        for name, sb, ss, ratio, rt in spec:
            lad = name.split(":")[0]
            vb, vs = 1000.0, rng.uniform(50, 5000)
            spb, sps_own = bspread[sb], rng.uniform(1, 4)
            D[(sd, sb)] = [0, 0, 3600.0, spb * 3600, 0, vb, 0]
            D[(sd, ss)] = [0, 0, 3600.0, sps_own * 3600, 0, vs, 0]
            sel[lad][sd] = name
            ls = math.log(vs / ratio / (vb + vs / ratio))
            lsp = math.log(sps_own * rt / spb)
            y = alpha[lad[0]] + 0.05 * ls - 0.1 * math.log(rt) + 0.03 * lsp
            truth[(lad, sd)] = y
            vtsv.append((lad, "1", sd, 0.0, 1.0, y, y - 0.01, 0.5))
    h, r, h2, r2 = pairrep.sec_xsec(pairs, sel, D, vtsv, grids=("1",))
    row = {(x[1], x[2]): x for x in r}
    fe = row[("isS", "underlying FE + spread")]
    got = [float(str(fe[i]).split()[0]) for i in (3, 4, 5)]
    check("xsec FE + spread coefficients", all(abs(a - b) < 1e-9 for a, b in zip(got, (0.05, -0.1, 0.03)))
          and fe[9] == "1.000", fe)
    check("xsec counts", fe[6:9] == [36, 12, 3], fe)
    want = statistics.fmean(truth[("U-a", sd)] - truth[("U-b", sd)] for sd in sel["U-a"])
    pr = [x for x in r2 if x[1] == "U"]
    check("xsec paired row", len(pr) == 1 and pr[0][2] == "a" and pr[0][3] == "b"
          and abs(float(pr[0][6].split()[0]) - want) < 1e-3 and pr[0][8] == 12, (pr, want))
    check("xsec no paired row without tick difference", not [x for x in r2 if x[1] == "V"], r2)


def solve_case():
    A = [[4.0, 1.0, 0.0], [1.0, 3.0, 1.0], [0.0, 1.0, 2.0]]
    X = [[1.0, -1.0], [2.0, 0.5], [-1.0, 3.0]]
    B = [[sum(A[i][k] * X[k][j] for k in range(3)) for j in range(2)] for i in range(3)]
    got = pairrep.solve(A, B)
    check("solve", all(abs(got[i][j] - X[i][j]) < 1e-12 for i in range(3) for j in range(2)), got)
    check("solve singular", pairrep.solve([[1.0, 2.0], [2.0, 4.0]], [[1.0], [2.0]]) is None)


def end_to_end():
    with tempfile.TemporaryDirectory() as root:
        rng = random.Random(7)
        files = tp.gen_random(rng, "20250203")
        paths = []
        for i, recs in enumerate(files):
            p = os.path.join(root, f"f{i}.ev.zst")
            tp.write_ev(p, recs)
            paths.append(p)
        pp = os.path.join(root, "pairs.tsv")
        open(pp, "w").write("T-t:H5 101 202 10 0.25 1 50 0.01\n")
        out = os.path.join(root, "20250203.tsv")
        subprocess.run([tp.PAIRLAB, "--pairs", pp, "--date", "20250203", "--out", out, "--lags", "2"] + paths,
                       check=True, capture_output=True)
        rep = os.path.join(root, "rep")
        mdir = os.path.join(root, "mbo")
        os.makedirs(mdir)
        # mbostat rows for both legs: S new orders all 1 lot, S aggressors 1-10 lots (<= 1 B contract)
        with open(os.path.join(mdir, "20250203.tsv"), "w") as f:
            f.write("O\t2025-02-03\t101\t10\t50\t2\t2\t2\t2\t2\t0\t0\t5\t1\t4\t20\t1\t1\t1\t1\t0\t0\t0\t9\t20\t4\t0\n")
            f.write("O\t2025-02-03\t202\t20\t20\t20\t0\t0\t0\t0\t0\t0\t10\t0\t5\t15\t2\t1\t1\t1\t0\t0\t0\t7\t15\t6\t1\n")
        r = subprocess.run([sys.executable, os.path.join(ROOT, "analysis", "pairrep.py"), "--pairs", pp, "--out", rep,
                            "--mbo-dir", mdir, out], capture_output=True, text=True)
        check("pairrep runs", r.returncode == 0, r.stderr[-2000:])
        if r.returncode:
            return
        s = open(os.path.join(rep, "summary.md")).read()
        check("xsec tsv written", os.path.exists(os.path.join(rep, "xsec.tsv")))
        for sec in ("## 1.", "## 2.", "## 3.", "## 4.", "## 5.", "## 6.", "## 7.", "## 8.", "## 9."):
            check(f"summary has {sec}", sec in s)
        # S: 20 new orders all 1 lot; 5 aggressors of 15 lots = 0.3 lots each = 0.3 B eq... (15 / 5 = 3 lots, 0.3 B eq),
        # all within 1-10 lots -> 1.000 <= 1 B contract; deletes / new = 0.5; groups not split 1 / 6
        check("orders S row", "| T-t | S | 1 | 20 | 1.00 | 1.000 | 1.000 | 5 | 3.00 | 0.300 | 0.400 | 1.000 | 1.40 | "
                              "0.500 | 0.167 |" in s, s[s.find("## 7."):])
        check("orders B row", "| T-t | B | 1 | 10 | 5.00 | 0.200 | 0.400 | 4 | 5.00 | 5.000 | 0.250 | 0.250 | 2.25 | "
                              "0.500 | 0.000 |" in s, s[s.find("## 7."):])
        check("ladder T-t selected once", "| T-t | 1 |" in s, s[:1500])
        vd = open(os.path.join(rep, "vecm_days.tsv")).read().splitlines()
        check("vecm rows for the four grids", [l.split("\t")[1] for l in vd[1:]] == ["1", "10", "100", "1000"], vd)
        # S copies B's mid 0-200 ms late: B leads (IS(S) below 1/2 on every grid), and the bounds are narrower
        # on the 1 ms grid than on the 1 s grid
        width = {}
        for line in vd[1:]:
            f = line.split("\t")
            check(f"B leads in the random streams ({f[1]} ms)", float(f[5]) < 0.5, line)
            width[f[1]] = float(f[4]) - float(f[3])
        check("1 ms bounds narrower than 1 s", width.get("1", 1) < width.get("1000", 0) / 10, width)
        # microprice rows (U): 1 ms and 10 ms; S copies B's mid, its sizes are noise: B still leads
        md = open(os.path.join(rep, "vecm_micro_days.tsv")).read().splitlines()
        check("microprice vecm rows for 1 and 10 ms", [l.split("\t")[1] for l in md[1:]] == ["1", "10"], md)
        for line in md[1:]:
            f = line.split("\t")
            check(f"B leads with the microprice ({f[1]} ms)", float(f[5]) < 0.5, line)
        check("section 9 labels the grid", "| 1 ms micro |" in s, s[s.find("## 9."):][:600])
        for name in ("xsec_micro.tsv", "xsec_micro_paired.tsv"):
            check(f"{name} written", os.path.exists(os.path.join(rep, name)))


def main():
    solve_case()
    cmean_case()
    ols_case()
    xsec_case()
    vecm_cases()
    end_to_end()
    if FAILS:
        print(f"{len(FAILS)} FAILED")
        sys.exit(1)
    print("all pairrep tests passed")


if __name__ == "__main__":
    main()
