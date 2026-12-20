#!/usr/bin/env python3
"""Tests of analysis/paperstats.py: inference helpers against hand / independent computations, additivity of
VECM sufficient statistics (whole day minus window = complement), and an end-to-end run on synthetic pairlab
files (selection, base / rth / eth variants, check against a per-day file, all sections written).

Run: python3 tests/test_paperstats.py
"""
import math
import os
import random
import statistics
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "analysis"))
import paperstats as PS  # noqa: E402
import pairrep as PR  # noqa: E402

FAILS = []


def check(name, ok, info=""):
    if not ok:
        print(f"FAIL {name} {info}")
        FAILS.append(name)


def near(a, b, tol=1e-9):
    return abs(a - b) <= tol * max(1.0, abs(b))


# ---------- inference helpers ----------
def test_nw():
    x = [1.0, 2.0, 3.0, 6.0]
    check("NW hand case, 1 lag", near(PS.nw_var_mean(x, 1), 1.0), PS.nw_var_mean(x, 1))
    rng = random.Random(1)
    y = [rng.gauss(0, 1) for _ in range(50)]
    check("NW with 0 lags = population variance / T", near(PS.nw_var_mean(y, 0), statistics.pvariance(y) / 50))


def test_regression_se():
    rng = random.Random(2)
    X, y, dates = [], [], []
    for d in range(30):
        for i in range(5):
            x1, x2 = rng.gauss(0, 1), rng.gauss(0, 1)
            X.append([x1, x2, 1.0])
            y.append(0.5 * x1 - 0.2 * x2 + 0.3 + rng.gauss(0, 1) + 0.3 * d / 30)
            dates.append(f"2025-01-{d:02d}")
    beta, inv, u = PS.ols(X, y)
    ref = PR.ols_cluster(X, y, dates)
    check("OLS beta = pairrep.ols_cluster", all(near(a, b) for a, b in zip(beta, ref[0])))
    check("clustered SE = pairrep.ols_cluster", all(near(a, b) for a, b in zip(PS.se_cluster(X, u, inv, dates), ref[1])))
    # one observation per date and 0 lags: Driscoll-Kraay = HC0
    X1, u1, d1 = X[::5], None, dates[::5]
    y1 = y[::5]
    b1, inv1, u1 = PS.ols(X1, y1)
    k = 3
    meat = [[sum(x[i] * x[j] * e * e for x, e in zip(X1, u1)) for j in range(k)] for i in range(k)]
    hc0 = PS.sandwich(inv1, meat)
    check("DK, 0 lags, one obs per date = HC0", all(near(a, b) for a, b in zip(PS.se_dk(X1, u1, inv1, d1, 0), hc0)))
    # DK with lags differs from 0 lags when scores are autocorrelated
    check("DK with lags differs", PS.se_dk(X, u, inv, dates, 5)[2] != PS.se_dk(X, u, inv, dates, 0)[2])


def test_boot():
    rng = random.Random(3)
    lo, hi = PS.block_boot([0.25] * 40, 5, 999, rng)
    check("bootstrap of a constant", near(lo, 0.25) and near(hi, 0.25))
    x = [rng.gauss(1.0, 1.0) for _ in range(300)]
    lo, hi = PS.block_boot(x, 5, 1999, random.Random(4))
    m = sum(x) / len(x)
    w = 2 * 1.96 / math.sqrt(300)
    check("bootstrap interval covers the mean", lo < m < hi, (lo, m, hi))
    check("bootstrap width ~ normal width for iid data", 0.65 * w < hi - lo < 1.35 * w, (hi - lo, w))
    s = PS.paired_stats([0.1, 0.2, 0.3, 0.2, 0.1, 0.3], random.Random(5))
    check("paired_stats mean and share", near(s["mean"], 0.2) and near(s["pos"], 1.0) and s["T"] == 6)


# ---------- VECM sufficient statistics ----------
def vstats(pB, pS, L, keep):
    """V-row values (pairlab layout) from observations k >= L + 1 with keep(k)."""
    P = 2 + 2 * L
    n = nz = 0
    sz = sz2 = 0.0
    cb = cs = 0
    XX = [[0.0] * P for _ in range(P)]
    XY = [[0.0, 0.0] for _ in range(P)]
    YY = [0.0, 0.0, 0.0]
    for k in range(len(pB)):
        if not keep(k):
            continue
        z = pB[k] - pS[k]
        nz += 1
        sz += z
        sz2 += z * z
        if k >= 1:
            cb += pB[k] != pB[k - 1]
            cs += pS[k] != pS[k - 1]
        if k < L + 1:
            continue
        y = (pB[k] - pB[k - 1], pS[k] - pS[k - 1])
        x = [1.0, pB[k - 1] - pS[k - 1]]
        for lag in range(1, L + 1):
            x += [pB[k - lag] - pB[k - lag - 1], pS[k - lag] - pS[k - lag - 1]]
        n += 1
        for i in range(P):
            for j in range(P):
                XX[i][j] += x[i] * x[j]
            XY[i][0] += x[i] * y[0]
            XY[i][1] += x[i] * y[1]
        YY[0] += y[0] * y[0]
        YY[1] += y[0] * y[1]
        YY[2] += y[1] * y[1]
    vals = [n, nz, sz, sz2, cb, cs] + [XX[i][j] for i in range(P) for j in range(i, P)]
    vals += [v for i in range(P) for v in XY[i]] + YY
    return vals


def series(rng, T, lead):
    """efficient price m; B and S follow with delays; lead in [0, 1] = probability that S moves first."""
    m = 0.0
    pB, pS = [], []
    b = s = 0.0
    for _ in range(T):
        if rng.random() < 0.3:
            m += rng.choice((-1.0, 1.0))
        if rng.random() < (0.3 + 0.5 * (1 - lead)):
            b = m
        if rng.random() < (0.3 + 0.5 * lead):
            s = m
        pB.append(b + 0.0)
        pS.append(s + 0.0)
    return pB, pS


def test_additivity():
    rng = random.Random(6)
    pB, pS = series(rng, 3000, 0.5)
    L = 2
    win = lambda k: 1000 <= k < 2200  # noqa: E731
    full = vstats(pB, pS, L, lambda k: True)
    part = vstats(pB, pS, L, win)
    comp = vstats(pB, pS, L, lambda k: not win(k))
    diff = PS.subtract({("a",): full}, {("a",): part})[("a",)]
    check("full - window = complement (values)", all(near(a, b, 1e-9) for a, b in zip(diff, comp)))
    r1, r2 = PR.vecm(PR.unpack_v(diff, L), L), PR.vecm(PR.unpack_v(comp, L), L)
    check("full - window = complement (IS)", r1 and r2 and near(r1["isS"], r2["isS"], 1e-9) and
          near(r1["csS"], r2["csS"], 1e-9))


# ---------- end to end ----------
LADDERS = [  # name sidB sidS ratio tickB dispB tickS dispS ; lead of S
    ("GC-MGC:J5", 1, 2, 10, 0.1, 1, 0.1, 1, 0.6),
    ("GC-QO:J5", 1, 3, 2, 0.1, 1, 0.25, 1, 0.2),
    ("ES-MES:H5", 4, 5, 10, 0.25, 1, 0.25, 1, 0.5),
]
DATES = ["2025-02-03", "2025-02-04", "2025-02-05", "2025-02-06", "2025-02-07", "2025-02-10", "2025-02-11",
         "2025-02-12", "2025-02-13", "2025-02-14", "2025-02-17", "2025-02-18"]


def write_case(root, L):
    rng = random.Random(7)
    with open(os.path.join(root, "pairs.tsv"), "w") as f:
        for lad in LADDERS:
            f.write(" ".join(str(v) for v in lad[:8]) + "\n")
    base, rth = os.path.join(root, "base"), os.path.join(root, "rth")
    os.makedirs(base)
    os.makedirs(rth)
    comp = {}
    for di, sd in enumerate(DATES):
        fb = open(os.path.join(base, f"{sd}.tsv"), "w")
        fr = open(os.path.join(rth, f"{sd}.tsv"), "w")
        seen = set()
        for name, sb, ss, ratio, *_, lead in LADDERS:
            # D rows: n_ev n_mid valid_s spread_s depth_s vol n_aggr (base: whole day, rth: the window part)
            for sid, vol in ((sb, 1000 + di), (ss, (300 if ss == 2 else 40) * ratio + di)):
                if (sid, "b") in seen:
                    continue
                seen.add((sid, "b"))
                fb.write(f"D\t{sd}\t{sid}\t100\t50\t{20 * 3600}\t{1.5 * 20 * 3600}\t{5 * 20 * 3600}\t{vol}\t10\n")
                fr.write(f"D\t{sd}\t{sid}\t40\t20\t{6 * 3600}\t{1.2 * 6 * 3600}\t{6 * 6 * 3600}\t{vol / 2}\t5\n")
            for kind in ("V", "U"):
                pB, pS = series(rng, 1500, lead)
                win = lambda k: 300 <= k < 900  # noqa: E731
                for grid in ("1", "10", "100"):
                    full = vstats(pB, pS, L, lambda k: True)
                    part = vstats(pB, pS, L, win)
                    comp[(kind, grid, name.split(":")[0], sd)] = vstats(pB, pS, L, lambda k: not win(k))
                    fb.write("\t".join([kind, sd, name, grid, str(L)] + [repr(float(v)) for v in full]) + "\n")
                    fr.write("\t".join([kind, sd, name, grid, str(L)] + [repr(float(v)) for v in part]) + "\n")
        fb.close()
        fr.close()
    return comp


def test_end_to_end():
    L = 1
    with tempfile.TemporaryDirectory() as root:
        comp = write_case(root, L)
        out = os.path.join(root, "out")
        r = subprocess.run([sys.executable, os.path.join(ROOT, "analysis", "paperstats.py"), "--pairs",
                            os.path.join(root, "pairs.tsv"), "--base", os.path.join(root, "base"), "--rth",
                            os.path.join(root, "rth"), "--l40", os.path.join(root, "base"), "--out", out,
                            "--workers", "2"], capture_output=True, text=True)
        check("end to end runs", r.returncode == 0, r.stderr[-2000:])
        if r.returncode:
            return
        md = open(os.path.join(out, "paper_stats.md")).read()
        for sec in range(1, 8):
            check(f"section {sec} written", f"## {sec}." in md)
        rows = [l.rstrip("\n").split("\t") for l in open(os.path.join(out, "days.tsv"))][1:]
        got = {(v, k, g, lad, sd): float(i) for v, k, g, lad, sd, lo, hi, i, *_ in rows}
        check("variants all/rth/eth/l40 estimated", {k[0] for k in got} == {"all", "rth", "eth", "l40"})
        check("only 1 and 10 ms grids", {k[2] for k in got} == {"1", "10"})
        n_eth = 0
        for (v, k, g, lad, sd), isS in got.items():
            if v == "eth":
                ref = PR.vecm(PR.unpack_v(comp[(k, g, lad, sd)], L), L)
                n_eth += 1
                check(f"eth = complement {k} {g} {lad} {sd}", ref and near(isS, ref["isS"], 1e-5), (isS, ref))
        check("eth estimates present", n_eth > 0)
        same = all(near(got[("l40",) + k[1:]], x) for k, x in got.items() if k[0] == "all")
        check("l40 run on the same files = all", same)
        check("paired GC rows (MGC − QO)", "MGC − QO" in md)
        check("weekends excluded", not any(k[4] in ("2025-02-08", "2025-02-09") for k in got))
        # the per-day check: write a vecm_days.tsv from the all-variant and verify 0 differences
        chk = os.path.join(root, "chk")
        os.makedirs(chk)
        with open(os.path.join(chk, "vecm_days.tsv"), "w") as f:
            f.write("ladder\tgrid_ms\tsd\tisS_lo\tisS_hi\tisS\tcsS\n")
            for v, k, g, lad, sd, lo, hi, i, c, *_ in rows:
                if v == "all" and k == "V":
                    f.write(f"{lad}\t{g}\t{sd}\t{lo}\t{hi}\t{i}\t{c}\n")
        r = subprocess.run([sys.executable, os.path.join(ROOT, "analysis", "paperstats.py"), "--pairs",
                            os.path.join(root, "pairs.tsv"), "--base", os.path.join(root, "base"), "--check-days",
                            chk, "--out", out, "--workers", "1"], capture_output=True, text=True)
        check("check-days run", r.returncode == 0 and ", 0 differ" in r.stdout, r.stdout[-500:] + r.stderr[-500:])


def main():
    test_nw()
    test_regression_se()
    test_boot()
    test_additivity()
    test_end_to_end()
    if FAILS:
        print(f"{len(FAILS)} FAILED")
        sys.exit(1)
    print("all paperstats tests passed")


if __name__ == "__main__":
    main()
