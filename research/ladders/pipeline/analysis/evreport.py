#!/usr/bin/env python3
"""Stage 6 report: event-clock predictability against cost, latency decay, exchange delay, delay spikes
and aggressor sweeps, from evlab output (*.lab.tsv, *.lab3.tsv or *.lab2.tsv;
lab3 = the evlab rerun with the sids_v3 labels). Python standard library only.

Usage: python3 analysis/evreport.py --sids SIDS_V2G [--suffix lab|lab2|lab3] [--beta-out FILE] LAB_DIR OUT_DIR

Each evlab file holds sufficient statistics keyed by (session date, product); two UTC-date files feed
one session date and are added up here. Periods: IS = session dates <= 2025-03-07, OOS >= 2025-03-10.

Predictability (all labels in ticks of the product):
- Ridge on z = [1, 10 features] fitted on IS moments (penalty 1e-4 * n on the non-intercept terms),
  one model per product and label. OOS R^2 = 1 - SSE / sum(y^2) on OOS moments (benchmark: zero
  forecast). Daily IC = per-day correlation of forecast and label; reported as mean and t (days).
- Univariate IC of every feature per label, same way.
- AUC of every binned feature (and prediction) for the direction of the next mid change, from the
  40-bin histograms (ties inside a bin count one half; binning lowers AUC slightly).
- Edge: trade in the direction of the feature (sign chosen on IS) when |u| >= threshold, for each
  clock combo (L, H). Gross = signed mid change in ticks; cost = hs (spread paid at entry and exit, at
  the actual times) + 2 fees in ticks. Net per event, pooled and day-weighted (t over days). Events
  overlap heavily, so only the day-level t is meaningful. The best IS cell per product (over features,
  combos and thresholds) is carried to OOS; the number of cells searched is reported (multiple testing).
- Cost of a taker round trip in ticks for event-clock labels: mean spread + 2 fees.
- Latency decay: OOS R^2 and IC of models whose label starts L after the event (L = 1 ms .. 1 s).

Exchange delay = pcap capture time - TransactTime (exchange match time), per product and session
(full UTC hours inside Asia / Europe / US windows of clock.session_windows). This includes CME's
publish path and the network to the capture point; it is not our order-entry latency. Spike test:
events whose delay is in or above the product-day's 99th-percentile bin vs the rest.

Sweeps: aggressor events by class (0: one level, < half the opposite best qty; 1: one level, >= half;
2: two levels; 3: three or more). m_h = aggressor sign * mid change from before the event to h after.
Continuation after the event = m_h - m_0; a follower pays mean spread + 2 fees.

--beta-out writes ridge coefficients for combos 1 s, 5 s and 30 s (L = 0) with the IS forecast sigma,
the input of `evlab --beta` (stage6.sh MODE=ev2), whose *.lab2.tsv adds the forecasts as features 10-12.
"""
import argparse
import array
import datetime as dt
import glob
import math
import os
import statistics
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from clock import load_config, session_windows  # noqa: E402
from costs6 import MULT, fee_usd  # noqa: E402

NF, NZ, NB, NEV, NC, NLB = 10, 11, 40, 9, 16, 82
NY = NEV + NC
NBV = 3 + 3 * NC                      # values per B bin: n, nup, ndn, (sy, syy, shs) x NC
EV_H = [1, 2, 5, 10, 20, 50, 100, 200, 500]
C_L = [0] * 8 + [0.001, 0.01, 0.1, 1.0] * 2
C_H = [0.1, 0.5, 1, 5, 10, 30, 60, 300] + [1] * 4 + [10] * 4
FEATS = ["qi", "cnt", "ofi10", "ofi100", "ofi5", "tfi10", "tfi100", "ret1s", "lead1s", "lead100",
         "pred1s", "pred5s", "pred30s"]
PRED_COMBO = [2, 3, 5]                # forecasts 10-12 target combos 1 s, 5 s, 30 s
FEAT_THR = [0.5, 0.8, 0.9]            # |u| thresholds for features (u in [-1, 1])
PRED_THR = [0.25, 0.5, 0.75]          # for forecasts u = pred / (4 sigma): 1, 2, 3 sigma
IS_END = dt.date(2025, 3, 7)
OOS_START = dt.date(2025, 3, 10)
LAMBDA = 1e-4
NAN = float("nan")
ORDER = ["ES", "NQ", "RTY", "M2K", "NIY", "ZN", "6E", "6J", "CL", "NG", "GOLD", "GC", "MGC", "SI", "HG"]


def combo_name(c):
    h = C_H[c]
    hs = f"{h:g}s"
    return f"H{hs}" if C_L[c] == 0 else f"L{C_L[c] * 1000:g}ms_H{hs}"


def label_name(lab):
    return f"E{EV_H[lab]}" if lab < NEV else combo_name(lab - NEV)


def period_of(sd):
    if sd <= IS_END:
        return "IS"
    if sd >= OOS_START:
        return "OOS"
    return None


def prod_sort(p):
    return (ORDER.index(p) if p in ORDER else 99, p)


# ---------- loading ----------

class Data:
    def __init__(self):
        self.A = {}                                   # (sd, prod) -> [n, smid, ssp, tick, nlead]
        self.ZZ = {}                                  # (sd, prod) -> 121 sums
        self.ZY = {}                                  # (sd, prod) -> NY lists of NZ + 1 (z'y, y'y)
        self.B = {}                                   # (sd, prod, feat) -> array NB * NBV
        self.L = defaultdict(lambda: [0] * NLB)       # (sd, prod, hour) -> counts
        self.S = {}                                   # (sd, prod, g) -> [n, a1, a5, nt, d1, d5]
        self.W = {}                                   # (sd, prod, cls) -> 10 sums
        self.files = 0


def add_into(store, key, vals):
    cur = store.get(key)
    if cur is None:
        store[key] = list(vals)
    else:
        for i, v in enumerate(vals):
            cur[i] += v


def load(paths):
    D = Data()
    for path in paths:
        D.files += 1
        with open(path) as f:
            for line in f:
                p = line.rstrip("\n").split("\t")
                kind = p[0]
                sd = dt.date.fromisoformat(p[1])
                prod = p[2]
                if kind == "A":
                    n, smid, ssp, tick, nlead = (float(v) for v in p[3:8])
                    cur = D.A.get((sd, prod))
                    if cur is None:
                        D.A[(sd, prod)] = [n, smid, ssp, tick, nlead]
                    else:
                        cur[0] += n; cur[1] += smid; cur[2] += ssp; cur[4] += nlead
                        cur[3] = tick
                elif kind == "ZZ":
                    add_into(D.ZZ, (sd, prod), [float(v) for v in p[3:3 + NZ * NZ]])
                elif kind == "ZY":
                    lab = int(p[3])
                    rows = D.ZY.setdefault((sd, prod), [[0.0] * (NZ + 1) for _ in range(NY)])
                    r = rows[lab]
                    for i, v in enumerate(p[4:4 + NZ + 1]):
                        r[i] += float(v)
                elif kind == "B":
                    ft, b = int(p[3]), int(p[4])
                    arr = D.B.get((sd, prod, ft))
                    if arr is None:
                        arr = D.B[(sd, prod, ft)] = array.array("d", bytes(8 * NB * NBV))
                    o = b * NBV
                    for i, v in enumerate(p[5:5 + NBV]):
                        arr[o + i] += float(v)
                elif kind == "L":
                    D.L[(sd, prod, int(p[3]))][int(p[4])] += int(p[5])
                elif kind == "S":
                    add_into(D.S, (sd, prod, int(p[4])), [float(v) for v in p[5:11]])
                elif kind == "W":
                    add_into(D.W, (sd, prod, int(p[3])), [float(v) for v in p[4:14]])
    return D


# ---------- linear algebra from moments ----------

def solve(M, v):
    n = len(v)
    a = [row[:] + [v[i]] for i, row in enumerate(M)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(a[r][c]))
        if abs(a[piv][c]) < 1e-300:
            raise ValueError("singular system")
        a[c], a[piv] = a[piv], a[c]
        for r in range(c + 1, n):
            f = a[r][c] / a[c][c]
            if f:
                for k in range(c, n + 1):
                    a[r][k] -= f * a[c][k]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (a[r][n] - sum(a[r][k] * x[k] for k in range(r + 1, n))) / a[r][r]
    return x


def mat(flat):
    return [flat[i * NZ:(i + 1) * NZ] for i in range(NZ)]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def quad(b, M):
    return sum(b[i] * dot(M[i], b) for i in range(len(b)))


def ridge(zz, zy, lam=LAMBDA):
    M = [row[:] for row in zz]
    n = zz[0][0]
    for i in range(1, NZ):
        M[i][i] += lam * n
    return solve(M, zy)


def corr(n, sx, sxx, sy, syy, sxy):
    if n < 3:
        return NAN
    vx, vy = sxx / n - (sx / n) ** 2, syy / n - (sy / n) ** 2
    if vx <= 0 or vy <= 0:
        return NAN
    return (sxy / n - sx / n * sy / n) / math.sqrt(vx * vy)


def pred_moments(beta, zz, zyl):
    """n, sum p, sum p^2, sum y, sum y^2, sum p y for forecast p = beta . z."""
    return zz[0][0], dot(beta, zz[0]), quad(beta, zz), zyl[0], zyl[NZ], dot(beta, zyl[:NZ])


def tstat(xs):
    xs = [x for x in xs if not math.isnan(x)]
    if len(xs) < 3:
        return (statistics.fmean(xs) if xs else NAN), NAN, len(xs)
    m = statistics.fmean(xs)
    s = statistics.stdev(xs)
    return m, (m / (s / math.sqrt(len(xs))) if s > 0 else NAN), len(xs)


# ---------- analyses ----------

def cost_table(D, display):
    """Per product: tick (real price units), tick value, fee ticks, mean spread ticks (all days).
    evlab's tick is the raw MDP3 tick (mantissa * 1e-9); real tick = raw tick * display factor."""
    agg = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])
    for (sd, prod), a in D.A.items():
        g = agg[prod]
        g[0] += a[0]; g[1] += a[1]; g[2] += a[2]; g[3] = a[3] / 1e9
    out = {}
    for prod, (n, smid, ssp, raw) in agg.items():
        tick = raw * display.get(prod, NAN)
        tv = tick * MULT.get(prod, NAN)
        fee_t = fee_usd(prod) / tv if tv == tv and tv > 0 else NAN
        mid_t = smid / n if n else NAN
        out[prod] = dict(n=n, tick=tick, tick_usd=tv, fee_ticks=fee_t, spread=ssp / n if n else NAN,
                         tick_bps=1e4 / mid_t if mid_t else NAN)
    return out


def pooled(D, prod, period):
    zz = [0.0] * (NZ * NZ)
    zy = [[0.0] * (NZ + 1) for _ in range(NY)]
    days = []
    for (sd, p), v in D.ZZ.items():
        if p != prod or period_of(sd) != period or (sd, p) not in D.ZY:
            continue
        days.append(sd)
        for i in range(NZ * NZ):
            zz[i] += v[i]
        for lab, r in enumerate(D.ZY[(sd, p)]):
            for i in range(NZ + 1):
                zy[lab][i] += r[i]
    return mat(zz), zy, sorted(days)


def predictability(D, prods, costs):
    rows, feat_rows, betas = [], [], {}
    for prod in prods:
        zz_is, zy_is, days_is = pooled(D, prod, "IS")
        zz_oos, zy_oos, days_oos = pooled(D, prod, "OOS")
        if zz_is[0][0] < 1000 or zz_oos[0][0] < 1000:
            continue
        for lab in range(NY):
            try:
                beta = ridge(zz_is, zy_is[lab][:NZ])
            except ValueError:
                continue
            betas[(prod, lab)] = beta
            rec = dict(prod=prod, label=label_name(lab), lab=lab)
            for per, zz, zy, days in (("IS", zz_is, zy_is, days_is), ("OOS", zz_oos, zy_oos, days_oos)):
                n, sp, spp, sy, syy, spy = pred_moments(beta, zz, zy[lab])
                sse = syy - 2 * spy + spp
                rec[f"n_{per}"] = n
                rec[f"sd_y_{per}"] = math.sqrt(max(syy / n - (sy / n) ** 2, 0))
                rec[f"r2_{per}"] = 1 - sse / syy if syy > 0 else NAN
                rec[f"ic_{per}"] = corr(n, sp, spp, sy, syy, spy)
                ics = []
                for sd in days:
                    zzd = mat(D.ZZ[(sd, prod)])
                    ics.append(corr(*pred_moments(beta, zzd, D.ZY[(sd, prod)][lab])))
                rec[f"icd_{per}"], rec[f"icd_t_{per}"], rec[f"days_{per}"] = tstat(ics)
                if lab == NEV + 2 and per == "IS":
                    rec["sigma_pred_IS"] = math.sqrt(max(spp / n - (sp / n) ** 2, 0))
                for f in range(NF):
                    ic = corr(n, zz[0][f + 1], zz[f + 1][f + 1], sy, syy, zy[lab][f + 1])
                    icd = []
                    for sd in days:
                        zzd, zyd = D.ZZ[(sd, prod)], D.ZY[(sd, prod)][lab]
                        icd.append(corr(zzd[0], zzd[f + 1], zzd[(f + 1) * NZ + f + 1], zyd[0], zyd[NZ], zyd[f + 1]))
                    m, t, nd = tstat(icd)
                    feat_rows.append(dict(prod=prod, period=per, label=label_name(lab), feat=FEATS[f],
                                          ic=ic, icd=m, icd_t=t, days=nd))
            c = costs.get(prod, {})
            rec["cost_ticks"] = c.get("spread", NAN) + 2 * c.get("fee_ticks", NAN)
            rows.append(rec)
    return rows, feat_rows, betas


def write_beta(path, D, prods, betas):
    with open(path, "w") as f:
        for prod in prods:
            zz_is, _, _ = pooled(D, prod, "IS")
            if zz_is[0][0] < 1000:
                continue
            for k, c in enumerate(PRED_COMBO):
                beta = betas.get((prod, NEV + c))
                if beta is None:
                    continue
                n = zz_is[0][0]
                m = dot(beta, zz_is[0]) / n
                sig = math.sqrt(max(quad(beta, zz_is) / n - m * m, 0))
                f.write(f"{prod} {k} {c} {sig:.17g} " + " ".join(f"{b:.17g}" for b in beta) + "\n")


def auc_of(arr):
    nup = [arr[b * NBV + 1] for b in range(NB)]
    ndn = [arr[b * NBV + 2] for b in range(NB)]
    U, Dn = sum(nup), sum(ndn)
    if U == 0 or Dn == 0:
        return NAN
    s, above = 0.0, 0.0
    for b in range(NB - 1, -1, -1):
        s += ndn[b] * (above + 0.5 * nup[b])
        above += nup[b]
    return s / (U * Dn)


def bins_of(thr):
    hi = int(round((thr + 1) * NB / 2))
    lo = int(round((1 - thr) * NB / 2)) - 1
    return hi, lo


def side_sums(arr, c, thr):
    """(n, signed gross sum with long above / short below, hs sum) for |u| >= thr, combo c."""
    hi, lo = bins_of(thr)
    n = g = h = 0.0
    for b in range(NB):
        if lo < b < hi:
            continue
        o = b * NBV
        sgn = 1.0 if b >= hi else -1.0
        n += arr[o]
        g += sgn * arr[o + 3 + 3 * c]
        h += arr[o + 3 + 3 * c + 2]
    return n, g, h


def edges(D, prods, costs):
    feats = sorted({ft for (_, _, ft) in D.B})
    out_auc, out_edge, best = [], [], []
    for prod in prods:
        fee2 = 2 * costs.get(prod, {}).get("fee_ticks", NAN)
        for ft in feats:
            keys = [(sd, prod, ft) for (sd, p, f) in D.B if p == prod and f == ft]
            if not keys:
                continue
            for per in ("IS", "OOS"):
                arr = array.array("d", bytes(8 * NB * NBV))
                for k in keys:
                    if period_of(k[0]) == per:
                        a = D.B[k]
                        for i in range(NB * NBV):
                            arr[i] += a[i]
                out_auc.append(dict(prod=prod, period=per, feat=FEATS[ft], n=sum(arr[b * NBV] for b in range(NB)),
                                    auc=auc_of(arr)))
            thrs = PRED_THR if ft >= NF else FEAT_THR
            combos = [PRED_COMBO[ft - NF]] if ft >= NF else range(NC)
            for c in combos:
                for thr in thrs:
                    rec = dict(prod=prod, feat=FEATS[ft], combo=combo_name(c), thr=thr)
                    sign = 1.0
                    for per in ("IS", "OOS"):
                        n = g = h = 0.0
                        daily = []
                        for k in keys:
                            if period_of(k[0]) != per:
                                continue
                            dn, dg, dh = side_sums(D.B[k], c, thr)
                            n += dn; g += dg; h += dh
                            if dn >= 10:
                                daily.append((dn, dg, dh))
                        if per == "IS":
                            sign = 1.0 if g >= 0 else -1.0
                        rec[f"n_{per}"] = n
                        rec[f"gross_{per}"] = sign * g / n if n else NAN
                        rec[f"hs_{per}"] = h / n if n else NAN
                        rec[f"net_{per}"] = rec[f"gross_{per}"] - rec[f"hs_{per}"] - fee2
                        m, t, nd = tstat([(sign * dg - dh) / dn - fee2 for dn, dg, dh in daily])
                        rec[f"netd_{per}"], rec[f"netd_t_{per}"], rec[f"days_{per}"] = m, t, nd
                    rec["sign"] = sign
                    out_edge.append(rec)
        cand = [r for r in out_edge if r["prod"] == prod and r["n_IS"] > 0 and not math.isnan(r["netd_IS"])]
        if cand:
            b = max(cand, key=lambda r: r["netd_IS"])
            best.append(dict(b, cells=len(cand)))
    return out_auc, out_edge, best


def lat_edges(k):
    if k == 0:
        return 0.0, 0.0
    if k == 1:
        return 0.0, 1.0
    lo = 10 ** ((k - 2) / 10)
    return lo, (10 ** ((k - 1) / 10) if k < NLB - 1 else math.inf)


def lat_pct(counts, q):
    tot = sum(counts)
    if tot == 0:
        return NAN
    target, cum = q * tot, 0
    for k, c in enumerate(counts):
        if c and cum + c >= target:
            lo, hi = lat_edges(k)
            if k <= 1:
                return hi if k == 1 else 0.0
            if math.isinf(hi):
                return lo
            frac = (target - cum) / c
            return lo * (hi / lo) ** frac
        cum += c
    return NAN


def session_of_hour(sd, h):
    w = session_windows(sd)
    for s in ("asia", "europe", "us"):
        a, b = w[s]
        if a <= h * 3600 and (h + 1) * 3600 <= b:
            return s
    return None


def latency(D, prods):
    agg = defaultdict(lambda: [0] * NLB)
    daily = defaultdict(lambda: [0] * NLB)
    for (sd, prod, h), cnt in D.L.items():
        per = period_of(sd)
        s = session_of_hour(sd, h) if h < 22 else None
        for key in ((prod, "all", "all"), (prod, s or "other", "all"), (prod, s or "other", per or "-")):
            a = agg[key]
            for k in range(NLB):
                a[k] += cnt[k]
        d = daily[(prod, sd)]
        for k in range(NLB):
            d[k] += cnt[k]
    rows = []
    for (prod, s, per), c in sorted(agg.items(), key=lambda kv: (prod_sort(kv[0][0]), kv[0][1], kv[0][2])):
        tot = sum(c)
        rows.append(dict(prod=prod, session=s, period=per, n=tot, share_le0=c[0] / tot if tot else NAN,
                         p50=lat_pct(c, 0.5), p90=lat_pct(c, 0.9), p99=lat_pct(c, 0.99), p999=lat_pct(c, 0.999)))
    drows = [dict(prod=prod, sd=sd, n=sum(c), p50=lat_pct(c, 0.5), p99=lat_pct(c, 0.99))
             for (prod, sd), c in sorted(daily.items(), key=lambda kv: (prod_sort(kv[0][0]), kv[0][1]))]
    return rows, drows


def spikes(D, prods):
    rows = []
    for prod in prods:
        for per in ("IS", "OOS"):
            g = {0: [0.0] * 6, 1: [0.0] * 6}
            for (sd, p, grp), v in D.S.items():
                if p == prod and period_of(sd) == per:
                    for i in range(6):
                        g[grp][i] += v[i]
            r = dict(prod=prod, period=per)
            for grp in (0, 1):
                n, a1, a5, nt, d1, d5 = g[grp]
                r[f"n{grp}"] = n
                r[f"abs1s_{grp}"] = a1 / n if n else NAN
                r[f"abs5s_{grp}"] = a5 / n if n else NAN
                r[f"ntr{grp}"] = nt
                r[f"dy1s_{grp}"] = d1 / nt if nt else NAN
                r[f"dy5s_{grp}"] = d5 / nt if nt else NAN
            r["ratio1s"] = r["abs1s_1"] / r["abs1s_0"] if r["abs1s_0"] else NAN
            rows.append(r)
    return rows


def sweeps(D, prods, costs):
    rows = []
    for prod in prods:
        c = costs.get(prod, {})
        cost = c.get("spread", NAN) + 2 * c.get("fee_ticks", NAN)
        for per in ("IS", "OOS"):
            for cls in range(4):
                tot = [0.0] * 10
                d1, d10 = [], []
                for (sd, p, k), v in D.W.items():
                    if p != prod or k != cls or period_of(sd) != per:
                        continue
                    for i in range(10):
                        tot[i] += v[i]
                    if v[0] >= 10:
                        d1.append((v[4] - v[2]) / v[0])
                        d10.append((v[6] - v[2]) / v[0])
                n = tot[0]
                if not n:
                    continue
                m1, t1, nd = tstat(d1)
                m10, t10, _ = tstat(d10)
                rows.append(dict(prod=prod, period=per, cls=cls, n=n, vol=tot[1] / n, m0=tot[2] / n, m1=tot[4] / n,
                                 m10=tot[6] / n, m60=tot[8] / n, sd_m60=math.sqrt(max(tot[9] / n - (tot[8] / n) ** 2, 0)),
                                 cont1=(tot[4] - tot[2]) / n, cont1_t=t1, cont10=(tot[6] - tot[2]) / n, cont10_t=t10,
                                 cont60=(tot[8] - tot[2]) / n, days=nd, cost=cost,
                                 net10=(tot[6] - tot[2]) / n - cost))
    return rows


# ---------- output ----------

def fmt(v, nd=4):
    if isinstance(v, float):
        if math.isnan(v):
            return "nan"
        if math.isinf(v):
            return "inf"
        return f"{v:.{nd}g}"
    return str(v)


def write_tsv(path, rows, cols=None):
    if not rows:
        open(path, "w").close()
        return
    cols = cols or list(rows[0].keys())
    with open(path, "w") as f:
        f.write("\t".join(cols) + "\n")
        for r in rows:
            f.write("\t".join(fmt(r.get(c, ""), 6) for c in cols) + "\n")


def md_table(f, header, rows):
    f.write("| " + " | ".join(header) + " |\n|" + "---|" * len(header) + "\n")
    for r in rows:
        f.write("| " + " | ".join(fmt(v) if not isinstance(v, str) else v for v in r) + " |\n")
    f.write("\n")


def summary(path, D, prods, costs, pred, feat_rows, auc, best, lat, spk, swp, ncells):
    by = {(r["prod"], r["label"]): r for r in pred}
    with open(path, "w") as f:
        f.write(f"# Stage 6 event study summary\n\nFiles read: {D.files}. IS = session dates <= {IS_END}, "
                f"OOS >= {OOS_START}. Labels and costs in ticks.\n\n")
        f.write("## 1. Cost and tick size\n\n")
        rows = []
        for p in prods:
            c = costs[p]
            sd1 = by.get((p, "H1s"), {}).get("sd_y_OOS", NAN)
            sd10 = by.get((p, "H10s"), {}).get("sd_y_OOS", NAN)
            sd60 = by.get((p, "H60s"), {}).get("sd_y_OOS", NAN)
            cost = c["spread"] + 2 * c["fee_ticks"]
            rows.append([p, c["tick"], c["tick_usd"], c["tick_bps"], c["spread"], c["fee_ticks"], cost, sd1, sd10, sd60,
                         cost / sd60 if sd60 else NAN, c["n"]])
        md_table(f, ["prod", "tick", "tick $", "tick bps", "mean spread", "fee/side", "RT cost", "sd 1s", "sd 10s",
                     "sd 60s", "cost/sd60", "events"], rows)
        f.write("## 2. Ridge OOS R^2 (%) by event-clock horizon (events ahead)\n\n")
        md_table(f, ["prod"] + [f"E{h}" for h in EV_H],
                 [[p] + [100 * by.get((p, f"E{h}"), {}).get("r2_OOS", NAN) for h in EV_H] for p in prods])
        f.write("## 3. Ridge OOS R^2 (%) and daily IC by clock horizon (L = 0)\n\n")
        hz = [combo_name(c) for c in range(8)]
        md_table(f, ["prod"] + hz, [[p] + [100 * by.get((p, h), {}).get("r2_OOS", NAN) for h in hz] for p in prods])
        md_table(f, ["prod"] + [h + " IC (t)" for h in hz],
                 [[p] + [f"{fmt(by.get((p, h), {}).get('icd_OOS', NAN), 3)} ({fmt(by.get((p, h), {}).get('icd_t_OOS', NAN), 3)})"
                         for h in hz] for p in prods])
        f.write("## 4. Latency decay: OOS R^2 (%) when the label starts L after the event\n\n")
        lat_cols = [("H1s", 2), ("L1ms_H1s", 8), ("L10ms_H1s", 9), ("L100ms_H1s", 10), ("L1000ms_H1s", 11),
                    ("H10s", 4), ("L1ms_H10s", 12), ("L10ms_H10s", 13), ("L100ms_H10s", 14), ("L1000ms_H10s", 15)]
        md_table(f, ["prod"] + [n for n, _ in lat_cols],
                 [[p] + [100 * by.get((p, n), {}).get("r2_OOS", NAN) for n, _ in lat_cols] for p in prods])
        f.write("## 5. Direction of the next mid change: AUC (OOS; IS in parentheses)\n\n")
        au = {(r["prod"], r["period"], r["feat"]): r["auc"] for r in auc}
        feats = [ft for ft in FEATS if any(k[2] == ft for k in au)]
        md_table(f, ["prod"] + feats,
                 [[p] + [f"{fmt(au.get((p, 'OOS', ft), NAN), 3)} ({fmt(au.get((p, 'IS', ft), NAN), 3)})" for ft in feats]
                  for p in prods])
        f.write("## 6. Univariate daily IC, OOS, label H1s (t over days)\n\n")
        fi = {(r["prod"], r["period"], r["label"], r["feat"]): r for r in feat_rows}
        md_table(f, ["prod"] + FEATS[:NF],
                 [[p] + [f"{fmt(fi.get((p, 'OOS', 'H1s', ft), {}).get('icd', NAN), 2)} "
                         f"({fmt(fi.get((p, 'OOS', 'H1s', ft), {}).get('icd_t', NAN), 2)})" for ft in FEATS[:NF]]
                  for p in prods])
        f.write(f"## 7. Best IS taker cell per product, carried to OOS ({ncells} cells searched in all)\n\n"
                "Net = gross - spread paid - 2 fees, ticks per trade; netd = day-weighted, t over days.\n\n")
        md_table(f, ["prod", "feat", "combo", "thr", "sign", "IS n", "IS gross", "IS hs", "IS netd (t)", "OOS n",
                     "OOS gross", "OOS hs", "OOS netd (t)"],
                 [[b["prod"], b["feat"], b["combo"], b["thr"], b["sign"], b["n_IS"], b["gross_IS"], b["hs_IS"],
                   f"{fmt(b['netd_IS'], 3)} ({fmt(b['netd_t_IS'], 3)})", b["n_OOS"], b["gross_OOS"], b["hs_OOS"],
                   f"{fmt(b['netd_OOS'], 3)} ({fmt(b['netd_t_OOS'], 3)})"] for b in best])
        f.write("## 8. Exchange delay (capture - TransactTime), microseconds, all dates\n\n")
        md_table(f, ["prod", "session", "n", "<=0 share", "p50", "p90", "p99", "p99.9"],
                 [[r["prod"], r["session"], r["n"], r["share_le0"], r["p50"], r["p90"], r["p99"], r["p999"]]
                  for r in lat if r["period"] == "all"])
        f.write("## 9. Delay spikes: events at or above the 99th-percentile delay bin (group 1) vs the rest\n\n"
                "abs = mean |mid change| after the event (ticks); d*y = aggressor sign * mid change, trade events.\n\n")
        md_table(f, ["prod", "period", "n1", "abs1s g0", "abs1s g1", "ratio", "d*y1s g0", "d*y1s g1", "d*y5s g0",
                     "d*y5s g1"],
                 [[r["prod"], r["period"], r["n1"], r["abs1s_0"], r["abs1s_1"], r["ratio1s"], r["dy1s_0"], r["dy1s_1"],
                   r["dy5s_0"], r["dy5s_1"]] for r in spk])
        f.write("## 10. Aggressor sweeps: markouts in aggressor direction (ticks) and continuation after the event\n\n"
                "class 0: one level, < half the opposite best; 1: one level, >= half; 2: two levels; 3: >= 3 levels.\n"
                "net10 = continuation to 10 s - (mean spread + 2 fees), a zero-latency taker follower.\n\n")
        md_table(f, ["prod", "period", "class", "n", "vol", "m0", "m1", "m10", "m60", "cont1 (t)", "cont10 (t)",
                     "cost", "net10"],
                 [[r["prod"], r["period"], r["cls"], r["n"], r["vol"], r["m0"], r["m1"], r["m10"], r["m60"],
                   f"{fmt(r['cont1'], 3)} ({fmt(r['cont1_t'], 3)})", f"{fmt(r['cont10'], 3)} ({fmt(r['cont10_t'], 3)})",
                   r["cost"], r["net10"]] for r in swp])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sids", required=True, help="SecurityID config (display factor per product)")
    ap.add_argument("--suffix", default="lab", choices=("lab", "lab2", "lab3"))
    ap.add_argument("--beta-out")
    ap.add_argument("lab_dir")
    ap.add_argument("out_dir")
    a = ap.parse_args()
    paths = sorted(glob.glob(os.path.join(a.lab_dir, f"*.{a.suffix}.tsv")))
    if not paths:
        sys.exit(f"no *.{a.suffix}.tsv in {a.lab_dir}")
    os.makedirs(a.out_dir, exist_ok=True)
    D = load(paths)
    prods = sorted({p for (_, p) in D.A}, key=prod_sort)
    display = {c["product"]: c["display"] for c in load_config(a.sids).values()}
    costs = cost_table(D, display)
    pred, feat_rows, betas = predictability(D, prods, costs)
    if a.beta_out:
        write_beta(a.beta_out, D, prods, betas)
    auc, edge, best = edges(D, prods, costs)
    lat, lat_daily = latency(D, prods)
    spk = spikes(D, prods)
    swp = sweeps(D, prods, costs)
    write_tsv(os.path.join(a.out_dir, "costs.tsv"), [dict(prod=p, **costs[p]) for p in prods])
    write_tsv(os.path.join(a.out_dir, "pred.tsv"), pred)
    write_tsv(os.path.join(a.out_dir, "feat_ic.tsv"), feat_rows)
    write_tsv(os.path.join(a.out_dir, "auc.tsv"), auc)
    write_tsv(os.path.join(a.out_dir, "edge.tsv"), edge)
    write_tsv(os.path.join(a.out_dir, "best.tsv"), best)
    write_tsv(os.path.join(a.out_dir, "latency.tsv"), lat)
    write_tsv(os.path.join(a.out_dir, "latency_daily.tsv"), lat_daily)
    write_tsv(os.path.join(a.out_dir, "spikes.tsv"), spk)
    write_tsv(os.path.join(a.out_dir, "sweeps.tsv"), swp)
    summary(os.path.join(a.out_dir, "summary.md"), D, prods, costs, pred, feat_rows, auc, best, lat, spk, swp, len(edge))
    print(f"evreport: {D.files} files, {len(prods)} products, {len(D.A)} keys -> {a.out_dir}", file=sys.stderr)


if __name__ == "__main__":
    main()
