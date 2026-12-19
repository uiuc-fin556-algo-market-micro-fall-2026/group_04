#!/usr/bin/env python3
"""Known-answer test of analysis/evreport.py on synthetic evlab rows.

Events are generated here (features x, labels y) for two products on IS and OOS days, written as the
evlab sufficient statistics (A, ZZ, ZY, B, L, S, W rows) split over two files per day, and the report is
checked against direct computation from the same events: OOS R^2 of the IS fit (exact linear label ->
R^2 1 and beta recovered), univariate daily IC, AUC from bins vs pairwise AUC of the bin indices,
edge of a threshold rule (sign picked on IS), latency percentiles of a known histogram, spike and sweep
averages, and the beta file.

Run: python3 tests/test_evreport.py
"""
import datetime as dt
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "analysis"))
import evreport as R  # noqa: E402

FAILS = []


def check(name, got, want, tol=1e-9):
    if isinstance(want, float) or isinstance(got, float):
        ok = (math.isnan(want) and math.isnan(got)) or abs(got - want) <= tol * max(1.0, abs(want))
    else:
        ok = got == want
    print(("ok   " if ok else "FAIL ") + f"{name}: got {got!r} want {want!r}")
    if not ok:
        FAILS.append(name)


BETA_TRUE = [0.1, 2.0, -1.0, 0.5, 0, 0, 0.3, 0, 0, 0, 0]       # label H1s of ES is exactly z . BETA_TRUE


def gen_day(rng, prod, n):
    ev = []
    for _ in range(n):
        x = [rng.uniform(-1, 1) for _ in range(R.NF)]
        z = [1.0] + x
        y = [rng.gauss(0, 1) + 0.8 * x[0] for _ in range(R.NY)]
        if prod == "ES":
            y[R.NEV + 2] = sum(b * v for b, v in zip(BETA_TRUE, z))
        hs = [rng.choice([1.0, 1.5, 2.0]) for _ in range(R.NC)]
        up = 1 if rng.random() < 0.5 + 0.3 * x[0] else 0
        ev.append((z, y, hs, up))
    return ev


def rows_of(sd, prod, ev, tick):
    key = f"{sd}\t{prod}"
    zz = [[0.0] * R.NZ for _ in range(R.NZ)]
    zy = [[0.0] * (R.NZ + 1) for _ in range(R.NY)]
    B = {}
    for z, y, hs, up in ev:
        for i in range(R.NZ):
            for j in range(R.NZ):
                zz[i][j] += z[i] * z[j]
        for lab in range(R.NY):
            for i in range(R.NZ):
                zy[lab][i] += z[i] * y[lab]
            zy[lab][R.NZ] += y[lab] ** 2
        for f in range(R.NF):
            b = min(max(int(math.floor((z[f + 1] + 1) * 0.5 * R.NB)), 0), R.NB - 1)
            v = B.setdefault((f, b), [0.0] * R.NBV)
            v[0] += 1; v[1] += up; v[2] += 1 - up
            for c in range(R.NC):
                v[3 + 3 * c] += y[R.NEV + c]; v[4 + 3 * c] += y[R.NEV + c] ** 2; v[5 + 3 * c] += hs[c]
    out = [f"A\t{key}\t{len(ev)}\t{len(ev) * 20000.0}\t{len(ev) * 1.25}\t{tick * 1e9}\t{len(ev)}"]
    out.append("ZZ\t" + key + "".join(f"\t{v!r}" for r in zz for v in r))
    for lab in range(R.NY):
        out.append(f"ZY\t{key}\t{lab}" + "".join(f"\t{v!r}" for v in zy[lab]))
    for (f, b), v in sorted(B.items()):
        out.append(f"B\t{key}\t{f}\t{b}" + "".join(f"\t{x!r}" for x in v))
    return out


def main():
    rng = random.Random(7)
    days = [dt.date(2025, 3, 3), dt.date(2025, 3, 4), dt.date(2025, 3, 5), dt.date(2025, 3, 6),
            dt.date(2025, 3, 11), dt.date(2025, 3, 12), dt.date(2025, 3, 13), dt.date(2025, 3, 14)]
    events = {}
    tmp = tempfile.mkdtemp(prefix="evreport_test_")
    try:
        lab = os.path.join(tmp, "lab")
        os.makedirs(lab)
        for k, sd in enumerate(days):
            fa, fb = [], []
            for prod, tick in (("ES", 25), ("CL", 1)):           # raw ticks; display 0.01 (sids.txt below)
                ev = gen_day(rng, prod, 300)
                events[(sd, prod)] = ev
                fa += rows_of(sd, prod, ev[:120], tick)        # two files per session date add up
                fb += rows_of(sd, prod, ev[120:], tick)
            # latency: ES hour 1 (asia): 10 events at bin 0, 80 at bin 32 (1000-1259 us), 10 at bin 52
            if sd == days[0]:
                fa += [f"L\t{sd}\tES\t1\t0\t10", f"L\t{sd}\tES\t1\t32\t80", f"L\t{sd}\tES\t1\t52\t10"]
                fa += [f"S\t{sd}\tES\t40\t0\t100\t50\t70\t40\t8\t12", f"S\t{sd}\tES\t40\t1\t10\t20\t30\t5\t-2\t-1"]
            fa.append(f"W\t{sd}\tES\t2\t20\t60\t{20 * 1.5}\t0\t{20 * 2.0}\t0\t{20 * (2.5 + 0.1 * k)}\t0\t{20 * 3.0}\t{20 * 9.5}")
            open(os.path.join(lab, f"{sd:%Y%m%d}a.lab.tsv"), "w").write("\n".join(fa) + "\n")
            open(os.path.join(lab, f"{sd:%Y%m%d}b.lab.tsv"), "w").write("\n".join(fb) + "\n")
        out = os.path.join(tmp, "out")
        beta = os.path.join(tmp, "beta.txt")
        sids = os.path.join(tmp, "sids.txt")
        open(sids, "w").write("# sid group contract tick_raw display\n1 ES ESH5 25 0.01\n2 CL CLJ5 1 0.01\n")
        p = subprocess.run([sys.executable, os.path.join(ROOT, "analysis", "evreport.py"), "--sids", sids,
                            "--beta-out", beta, lab, out],
                           capture_output=True, text=True)
        print(p.stderr.strip())
        if p.returncode:
            print(p.stdout)
            sys.exit("evreport failed")

        def read(name):
            rows = [l.rstrip("\n").split("\t") for l in open(os.path.join(out, name))]
            return [dict(zip(rows[0], r)) for r in rows[1:]]

        pred = {(r["prod"], r["label"]): r for r in read("pred.tsv")}
        check("ES H1s exact linear label: OOS R^2", float(pred[("ES", "H1s")]["r2_OOS"]), 1.0, 1e-5)
        bl = [l.split() for l in open(beta)]
        es1 = next(b for b in bl if b[0] == "ES" and b[1] == "0")
        check("beta file combo of forecast 0", es1[2], "2")
        for i, b in enumerate(BETA_TRUE):
            check(f"beta ES H1s b{i}", float(es1[4 + i]), b, 1e-3)
        check("beta lines (2 products x 3)", len(bl), 6)

        # direct: OOS R^2 of the IS ridge for CL label E10 (lab 3)
        def sums(prod, per, lab_i):
            zz = [[0.0] * R.NZ for _ in range(R.NZ)]
            zy = [0.0] * R.NZ
            for (sd, pp), ev in events.items():
                if pp == prod and R.period_of(sd) == per:
                    for z, y, _, _ in ev:
                        for i in range(R.NZ):
                            zy[i] += z[i] * y[lab_i]
                            for j in range(R.NZ):
                                zz[i][j] += z[i] * z[j]
            return zz, zy
        zz, zy = sums("CL", "IS", 3)
        b = R.ridge(zz, zy)
        sse = syy = 0.0
        for (sd, pp), ev in events.items():
            if pp == "CL" and R.period_of(sd) == "OOS":
                for z, y, _, _ in ev:
                    e = y[3] - sum(bi * zi for bi, zi in zip(b, z))
                    sse += e * e
                    syy += y[3] ** 2
        check("CL E10 OOS R^2 vs direct", float(pred[("CL", "E10")]["r2_OOS"]), 1 - sse / syy, 1e-5)

        # univariate daily IC of qi for CL H5s (lab NEV + 3), OOS
        def pcorr(xs, ys):
            n = len(xs)
            mx, my = sum(xs) / n, sum(ys) / n
            sxy = sum((a - mx) * (c - my) for a, c in zip(xs, ys))
            return sxy / math.sqrt(sum((a - mx) ** 2 for a in xs) * sum((c - my) ** 2 for c in ys))
        ics = [pcorr([z[1] for z, _, _, _ in events[(sd, "CL")]], [y[R.NEV + 3] for _, y, _, _ in events[(sd, "CL")]])
               for sd in days if R.period_of(sd) == "OOS"]
        m = sum(ics) / len(ics)
        fi = {(r["prod"], r["period"], r["label"], r["feat"]): r for r in read("feat_ic.tsv")}
        check("CL qi H5s OOS daily IC mean", float(fi[("CL", "OOS", "H5s", "qi")]["icd"]), m, 1e-5)

        # AUC of qi for ES, IS: pairwise over bin indices with ties = 1/2
        ups, dns = [], []
        for (sd, pp), ev in events.items():
            if pp == "ES" and R.period_of(sd) == "IS":
                for z, _, _, up in ev:
                    bi = min(max(int(math.floor((z[1] + 1) * 0.5 * R.NB)), 0), R.NB - 1)
                    (ups if up else dns).append(bi)
        s = sum(1.0 if u > d else 0.5 if u == d else 0.0 for u in ups for d in dns)
        auc = {(r["prod"], r["period"], r["feat"]): r for r in read("auc.tsv")}
        check("ES qi IS AUC vs pairwise", float(auc[("ES", "IS", "qi")]["auc"]), s / (len(ups) * len(dns)), 1e-5)

        # edge: ES, feature ofi10 (x index 2), combo 3 (H5s), thr 0.5; sign from IS gross
        fee2 = 2 * 2.5 / (25 * 0.01 * 50)
        res = {}
        sign = 1.0
        for per in ("IS", "OOS"):
            g = h = n = 0.0
            daily = []
            for sd in days:
                if R.period_of(sd) != per:
                    continue
                dg = dh = dn = 0.0
                for z, y, hs, _ in events[(sd, "ES")]:
                    u = z[3]
                    bi = min(max(int(math.floor((u + 1) * 0.5 * R.NB)), 0), R.NB - 1)
                    if bi >= 30 or bi <= 9:
                        dn += 1; dg += (1 if bi >= 30 else -1) * y[R.NEV + 3]; dh += hs[3]
                g += dg; h += dh; n += dn
                daily.append((dn, dg, dh))
            if per == "IS":
                sign = 1.0 if g >= 0 else -1.0
            res[per] = (n, sign * g / n - h / n - fee2, sum((sign * a - c) / d - fee2 for d, a, c in daily) / len(daily))
        edge = [r for r in read("edge.tsv") if r["prod"] == "ES" and r["feat"] == "ofi10" and r["combo"] == "H5s"
                and r["thr"] == "0.5"][0]
        check("edge sign from IS", float(edge["sign"]), sign)
        for per in ("IS", "OOS"):
            check(f"edge n {per}", float(edge[f"n_{per}"]), res[per][0])
            check(f"edge pooled net {per}", float(edge[f"net_{per}"]), res[per][1], 1e-5)
            check(f"edge day-weighted net {per}", float(edge[f"netd_{per}"]), res[per][2], 1e-5)
        best = read("best.tsv")
        check("best rows (one per product)", sorted(r["prod"] for r in best), ["CL", "ES"])
        check("cells per product (10 feats x 16 combos x 3 thr)", best[0]["cells"], "480")

        # latency: ES asia: 10% at <= 0, 80% in [10^3.0, 10^3.1) us, 10% in [10^5, 10^5.1)
        lat = [r for r in read("latency.tsv") if r["prod"] == "ES" and r["session"] == "asia" and r["period"] == "all"][0]
        check("latency n", lat["n"], "100")
        check("latency share <= 0", float(lat["share_le0"]), 0.1)
        check("latency p50 (interpolated in bin 32)", float(lat["p50"]), 1000 * 10 ** (0.1 * 40 / 80), 1e-5)
        check("latency p99 (bin 52)", float(lat["p99"]), 1e5 * 10 ** (0.1 * 9 / 10), 1e-5)

        sp = [r for r in read("spikes.tsv") if r["prod"] == "ES" and r["period"] == "IS"][0]
        check("spike abs1s g0", float(sp["abs1s_0"]), 0.5)
        check("spike abs1s g1", float(sp["abs1s_1"]), 2.0)
        check("spike ratio", float(sp["ratio1s"]), 4.0)
        check("spike d*y1s g1", float(sp["dy1s_1"]), -0.4)

        sw = [r for r in read("sweeps.tsv") if r["prod"] == "ES" and r["period"] == "IS" and r["cls"] == "2"][0]
        check("sweep n (4 IS days x 20)", float(sw["n"]), 80.0)
        check("sweep vol", float(sw["vol"]), 3.0)
        check("sweep cont1 = m1 - m0", float(sw["cont1"]), 0.5)
        check("sweep cont10 (k = 0..3)", float(sw["cont10"]), 1.0 + 0.15)
        check("sweep cost = spread + 2 fees", float(sw["cost"]), 1.25 + fee2)
        costs = {r["prod"]: r for r in read("costs.tsv")}
        check("ES tick (raw 25 x display 0.01)", float(costs["ES"]["tick"]), 0.25)
        check("CL tick value USD (0.01 x 1000)", float(costs["CL"]["tick_usd"]), 10.0)
        check("CL fee ticks per side", float(costs["CL"]["fee_ticks"]), 0.25)
        check("summary written", os.path.getsize(os.path.join(out, "summary.md")) > 1000, True)
    finally:
        shutil.rmtree(tmp)
    if FAILS:
        print(f"\n{len(FAILS)} checks failed")
        sys.exit(1)
    print("\nall checks passed")


if __name__ == "__main__":
    main()
