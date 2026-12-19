#!/usr/bin/env python3
"""Monte Carlo: information shares of two contracts that differ only in tick size.

Model (time step = 1 ms, prices in ticks of B, the larger contract):
  efficient price  m_t: with probability LAM per step a jump N(0, SJ^2)
  fair value       f_i,t = m at contract i's last refresh; refreshes are Bernoulli(r_i) per step, independent
                   across contracts. With r_B = r_S both contracts lead on half of the news by symmetry.
  quotes           one-tick spread on contract i's grid of k_i B ticks: bid = k floor(f / k), ask = bid + k
  mid              (bid + ask) / 2: changes only when f crosses a grid line (sticky for a coarse tick)
  microprice       bid + k * clip((f - bid) / k + ETA * e, 0, 1), e ~ N(0, 1) redrawn when f changes: queue
                   imbalance is a monotone signal of where the fair value sits inside the spread, with noise that
                   is a fixed fraction ETA of the spread (ETA = 0: the microprice equals the fair value)
B has k = 1. Information shares come from a VECM with L = 20 lags on the 1 ms grid, estimated with
analysis/pairrep.vecm on sufficient statistics in pairlab's layout, i.e. exactly as on the data.

Part A (calibration): S/B ratio of mid changes and the mid-based IS of an equally informed S, by jump size SJ
  and tick ratio k; the data give the ratio of mid changes per hour of the coarse-tick contracts to B's.
Part B: with the chosen SJ, IS(S) from the fair value, the mid and the microprice (ETA grid), equal and
  unequal information (r_S = r_B / 2), k in {1, 2, 2.5, 4, 5}.

Usage: python3 sim/midquote_bias.py OUTDIR [--reps N] [--steps T] [--sj SJ]   (no --sj: part A only)
"""
import argparse
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "pipeline", "analysis"))
import pairrep as PR  # noqa: E402

L = 20
LAM = 0.02
CHUNK = 250_000


def suff_stats(pB, pS):
    """VECM sufficient statistics in pairlab's V-row layout (all steps usable)."""
    P = 2 + 2 * L
    dB, dS = np.diff(pB), np.diff(pS)          # d[k-1] = p[k] - p[k-1]
    z = pB - pS
    T = len(pB)
    XX = np.zeros((P, P))
    XY = np.zeros((P, 2))
    YY = np.zeros(3)
    n = 0
    for k0 in range(L + 1, T, CHUNK):
        k1 = min(T, k0 + CHUNK)
        ks = np.arange(k0, k1)
        X = np.empty((len(ks), P))
        X[:, 0] = 1.0
        X[:, 1] = z[ks - 1]
        for lag in range(1, L + 1):
            X[:, 2 * lag] = dB[ks - lag - 1]
            X[:, 2 * lag + 1] = dS[ks - lag - 1]
        Y = np.column_stack([dB[ks - 1], dS[ks - 1]])
        XX += X.T @ X
        XY += X.T @ Y
        YY += [Y[:, 0] @ Y[:, 0], Y[:, 0] @ Y[:, 1], Y[:, 1] @ Y[:, 1]]
        n += len(ks)
    vals = [float(n), float(T), float(z.sum()), float(z @ z), float(np.count_nonzero(dB)), float(np.count_nonzero(dS))]
    vals += [float(XX[i, j]) for i in range(P) for j in range(i, P)]
    vals += [float(XY[i, j]) for i in range(P) for j in range(2)]
    vals += [float(v) for v in YY]
    return vals


def simulate(rng, T, kS, rB, rS, sj, etas):
    jump = rng.random(T) < LAM
    m = np.cumsum(np.where(jump, rng.normal(0.0, sj, T), 0.0)) + 1000.0
    idx = np.arange(T)
    out = {}
    for name, k, r in (("B", 1.0, rB), ("S", kS, rS)):
        ref = rng.random(T) < r
        ref[0] = True
        f = m[np.maximum.accumulate(np.where(ref, idx, 0))]
        chg = np.r_[True, f[1:] != f[:-1]]
        e = rng.normal(0.0, 1.0, T)[np.maximum.accumulate(np.where(chg, idx, 0))]
        bid = k * np.floor(f / k)
        d = dict(f=f, mid=bid + k / 2)
        for eta in etas:
            d[f"mic{eta:g}"] = bid + k * np.clip((f - bid) / k + eta * e, 0.0, 1.0)
        out[name] = d
    return out


def est(pB, pS):
    return PR.vecm(PR.unpack_v(suff_stats(pB, pS), L), L)


def chg_ratio(sm):
    return np.count_nonzero(np.diff(sm["S"]["mid"])) / np.count_nonzero(np.diff(sm["B"]["mid"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("outdir")
    ap.add_argument("--reps", type=int, default=8)
    ap.add_argument("--steps", type=int, default=1_500_000)
    ap.add_argument("--sj", type=float, default=None, help="skip part A and run part B with this jump size")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    if a.sj is None:
        with open(os.path.join(a.outdir, "calib.tsv"), "w") as fo:
            fo.write("sj\tkS\trep\tchg_ratio\tisS_mid\n")
            for sj in (0.25, 0.4, 0.6, 0.9, 1.4):
                for kS in (1.0, 2.5, 4.0, 5.0):
                    for rep in range(4):
                        rng = np.random.default_rng([1, int(sj * 100), int(kS * 10), rep])
                        sm = simulate(rng, a.steps, kS, 0.2, 0.2, sj, ())
                        cr = chg_ratio(sm)
                        r = est(sm["B"]["mid"], sm["S"]["mid"])
                        v = r["isS"] if r else float("nan")
                        fo.write(f"{sj}\t{kS}\t{rep}\t{cr:.4f}\t{v:.4f}\n")
                        print(f"A sj={sj} k={kS} rep={rep} ratio={cr:.3f} isS_mid={v:.3f}", flush=True)
        return
    etas = (0.0, 0.05, 0.1, 0.2)
    with open(os.path.join(a.outdir, "main.tsv"), "w") as fo:
        fo.write("sj\tkS\trB\trS\trep\tprice\tchg_ratio\tisS_lo\tisS_hi\tisS\tcsS\tilsS\n")
        for rS in (0.2, 0.1):
            for kS in (1.0, 2.0, 2.5, 4.0, 5.0):
                for rep in range(a.reps):
                    rng = np.random.default_rng([2, int(kS * 10), int(rS * 100), rep])
                    sm = simulate(rng, a.steps, kS, 0.2, rS, a.sj, etas)
                    cr = chg_ratio(sm)
                    msg = []
                    for price in sm["S"]:
                        r = est(sm["B"][price], sm["S"][price])
                        if r is None:
                            continue
                        fo.write(f"{a.sj}\t{kS}\t0.2\t{rS}\t{rep}\t{price}\t{cr:.4f}\t{r['isS_lo']:.5f}\t"
                                 f"{r['isS_hi']:.5f}\t{r['isS']:.5f}\t{r['csS']:.5f}\t{r['ilsS']:.5f}\n")
                        msg.append(f"{price}={r['isS']:.3f}")
                    print(f"B k={kS} rS={rS} rep={rep} ratio={cr:.3f} " + " ".join(msg), flush=True)


if __name__ == "__main__":
    main()
