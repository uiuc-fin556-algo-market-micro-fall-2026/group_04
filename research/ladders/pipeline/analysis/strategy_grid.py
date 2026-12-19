#!/usr/bin/env python3
"""Stage 5: a pre-registered grid of latency-insensitive strategies and parameters, cost-aware,
with in-sample selection, out-of-sample tests and multiple-testing control.
Python standard library only.

Usage: python3 analysis/strategy_grid.py SIDS_CONFIG ALL_BKT_TSV FRONT_TSV OUTDIR [FEE_USD_PER_SIDE [BOOT]]

Written 2026-12-04, after Stage 4 (analysis/strategies.py) had been run on all dates. Everything
below was fixed before this grid was first run; nothing is added or dropped after seeing its results.

Data, prices and costs are those of Stage 4: front month, thin days skipped, Monday-Friday session
dates; the price at a 5-minute boundary T is the mid at the end of the bucket ending at T; every leg
crosses half the bucket's time-weighted relative spread on entry and on exit and pays 2 x FEE per
contract (default USD 2.50 per side). A position is entered when its signal is complete (bar-close
assumption); robustness: the selected rules are re-run with entry 5 minutes later and the same exit.
Times follow Tokyo / London / New York local time across the 2025 DST switches
(clock.session_windows). "Previous close" means the previous Monday-Friday date, so a gap in the
data (4/8, 4/9) gives no signal rather than a stale one.

Families (each includes both directions: with / against the signal):
  open      Session-open flow. Opens asia/europe/us; signal window W = 5, 15, 30 min after the open;
            signal = mid return, aggressor volume imbalance (buy-sell)/(buy+sell), summed best-level
            OFI, or time-weighted L1 queue imbalance; hold H = 15, 30, 60, 120 min from open + W;
            filter all / strong (|signal| at or above the 2/3 quantile of the same product's previous
            20 dates, at least 10 needed). 576 rules. Stage 4 showed open flow tends to reverse, so
            for this family the out-of-sample period is not clean (we have already seen it).
  orb       Opening-range breakout. Range = mid high/low over the first W = 15, 30, 60 min; the first
            5-minute close outside the range triggers; break (with) or fade (against); exit after
            60 min or at the session end; stop none / one range width against the entry price,
            checked at 5-minute closes. 72 rules.
  intraday  Intraday momentum (S1a generalised): signal = return previous close -> NY open + 30 min,
            previous close -> NY open, NY open -> + 60 min, previous close -> close - 60 min; trade
            the last 30 or 60 min before the product's close, or the 60 min after the signal. 22 rules.
  relay     Session relay (S1b generalised): asia -> europe, europe -> us, asia -> us,
            asia+europe -> us, previous us -> asia; trade the full next session or its first
            60 / 120 min. 30 rules.
  shock     Large 5-minute moves (low-frequency version of S3): in each session, at every 5-minute
            close, z = return over L = 1 or 3 buckets / local volatility (1-second realised variance
            of the 12 buckets before the move); trigger |z| >= 2.5 or 4; filter all / thin (top-5
            depth during the move below half its level in the hour before); hold 15, 30, 60 min; one
            position at a time. 144 rules.
  pairs     Relative value ES/NQ, ES/RTY, NQ/RTY, GOLD/SI in the europe and us sessions:
            x = volatility-scaled return difference over L = 6 or 12 buckets, standardised by its
            previous 200 values (at least 50); trigger |z| >= 2 or 3; equal-notional legs; converge
            (short the leg that rose more) or diverge; hold 30 or 60 min; one position at a time.
            32 rules; P&L in bps of one leg's notional, both legs' costs charged.
  drift     Unconditional time-of-day positions (the overnight drift around the European open,
            Boyarchenko, Larsen and Whelan 2023): asia, europe, us sessions, London open +/- 60 min,
            NY first 60 min, NY last 60 min; long or short. 12 rules.

Portfolios ("groups"): equal weight across all units (ALL), each asset class with two or more units,
and each single unit (a product, or a pair for `pairs`). Daily P&L of a unit = sum of its trades' net
bps that day, 0 when it does not trade; a group's daily P&L = mean over its units eligible that day
(front month, not thin). Every series uses the same calendar of session dates.

Tests (in = session dates <= 03-07, out = >= 03-10):
  1. Primary: per family, the rule with the largest in-sample t of the ALL portfolio (at least 8
     active in-sample days) is tested out of sample (one-sided, net > 0). Secondary: the same over
     every group, single products included. Benjamini-Hochberg over these 14 tests.
  2. Whole grid, full sample: every series with at least 10 active days; Benjamini-Hochberg q and a
     Romano-Wolf single-step adjusted p from a studentised max-|t| stationary bootstrap of days
     (mean block 5 days, BOOT resamples, default 999, fixed seed).
  3. Deflated Sharpe ratio (Bailey and Lopez de Prado 2014) of the best ALL series and of the best
     series overall, with N = number of series tried.

Outputs in OUTDIR: grid.tsv (every rule x group x sample), selected.tsv, trades_selected.tsv,
summary.md.
"""
import datetime as dt
import math
import operator
import os
import random
import statistics
import sys
import time
from collections import defaultdict, deque

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from clock import load_config, session_windows  # noqa: E402
from strategies import (BUCKET, CLOSE_AFTER_NY_OPEN, IN_END, MULT, NAN, OUT_START, Market, bh,  # noqa: E402
                        fnum, load_front, utc0)

NORM = statistics.NormalDist()
FIELDS = ("valid_s", "rspread_bps", "mid_o", "mid_c", "buy_vol", "sell_vol", "ofi1",   # Market() layout
          "mid_h", "mid_l", "imb1", "bd5", "ad5", "d5_s", "rv1s", "n_rv")
F = {k: i for i, k in enumerate(FIELDS)}
CLASS = {"ES": "equity", "NQ": "equity", "RTY": "equity", "NIY": "equity", "ZN": "rates",
         "CL": "energy", "NG": "energy", "GOLD": "metals", "SI": "metals", "HG": "metals",
         "6E": "fx", "6J": "fx"}
PAIRS = (("ES", "NQ"), ("ES", "RTY"), ("NQ", "RTY"), ("GOLD", "SI"))
SESS = ("asia", "europe", "us")
FAMILIES = ("open", "orb", "intraday", "relay", "shock", "pairs", "drift")
WITH = {1: "with", -1: "against"}
MIN_ACTIVE_IN, MIN_ACTIVE_ALL = 8, 10
DELAY_S = 300
EMC = 0.5772156649015329

# Parameter lists (the pre-registered grid).
OPEN_W, OPEN_X, OPEN_H, OPEN_F = (5, 15, 30), ("ret", "vimb", "ofi", "limb"), (15, 30, 60, 120), ("all", "strong")
ORB_W, ORB_EXIT, ORB_STOP = (15, 30, 60), ("60", "end"), ("none", "range")
INTRA = {"pc_o30": ("last30", "last60", "next60"), "pc_o": ("last30", "last60", "next60"),
         "o_o60": ("last30", "last60", "next60"), "pc_c60": ("last30", "last60")}
RELAY = ("asia>europe", "europe>us", "asia>us", "asiaeurope>us", "us>asia")
RELAY_H = ("full", "first60", "first120")
SHOCK_L, SHOCK_K, SHOCK_F, SHOCK_H = (1, 3), (2.5, 4), ("all", "thin"), (15, 30, 60)
PAIR_S, PAIR_L, PAIR_K, PAIR_H = ("europe", "us"), (6, 12), (2, 3), (30, 60)
DRIFT = ("asia", "europe", "us", "ldn_open", "ny_first60", "ny_last60")


def rule_keys():
    """Every rule of the grid, in a fixed order."""
    ks = []
    for s in SESS:
        for W in OPEN_W:
            for X in OPEN_X:
                for filt in OPEN_F:
                    for H in OPEN_H:
                        for d in (1, -1):
                            ks.append(f"open|{s}|W{W}|{X}|H{H}|{WITH[d]}|{filt}")
    for s in SESS:
        for W in ORB_W:
            for ex in ORB_EXIT:
                for stop in ORB_STOP:
                    for d in (1, -1):
                        ks.append(f"orb|{s}|W{W}|exit{ex}|stop_{stop}|{'break' if d > 0 else 'fade'}")
    for name, holds in INTRA.items():
        for h in holds:
            for d in (1, -1):
                ks.append(f"intraday|{name}|{h}|{WITH[d]}")
    for name in RELAY:
        for h in RELAY_H:
            for d in (1, -1):
                ks.append(f"relay|{name}|{h}|{WITH[d]}")
    for s in SESS:
        for L in SHOCK_L:
            for k in SHOCK_K:
                for filt in SHOCK_F:
                    for H in SHOCK_H:
                        for d in (1, -1):
                            ks.append(f"shock|{s}|L{L}|k{k}|{filt}|H{H}|{WITH[d]}")
    for s in PAIR_S:
        for L in PAIR_L:
            for k in PAIR_K:
                for H in PAIR_H:
                    for d in (1, -1):
                        ks.append(f"pairs|{s}|L{L}|k{k}|H{H}|{'converge' if d > 0 else 'diverge'}")
    for name in DRIFT:
        for d in (1, -1):
            ks.append(f"drift|{name}|{'long' if d > 0 else 'short'}")
    return ks


def load_buckets(path, sids):
    """(sid, t) -> tuple of FIELDS (the first 7 in the layout strategies.Market expects)."""
    out = {}
    with open(path) as f:
        hdr = f.readline().rstrip("\n").split("\t")
        ix = [hdr.index(k) for k in FIELDS]
        it, isid = hdr.index("t"), hdr.index("sid")
        for line in f:
            row = line.rstrip("\n").split("\t")
            if len(row) < len(hdr) or row[0] == "t":
                continue
            sid = int(row[isid])
            if sid in sids:
                out[(sid, int(float(row[it])))] = tuple(fnum(row[i]) for i in ix)
    return out


def sgn(x):
    return 1 if x > 0 else -1


def prev_bday(sd):
    d = sd - dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


def windows(sd):
    base = utc0(sd)
    return {s: (base + a, base + b) for s, (a, b) in session_windows(sd).items()}


def fast_sd(xs):
    n = len(xs)
    m = math.fsum(xs) / n
    return math.sqrt(math.fsum((x - m) ** 2 for x in xs) / n)


class Ctx:
    def __init__(self, cfg, front, bk, fee, delay=0):
        self.cfg, self.front, self.bk, self.fee, self.delay = cfg, front, bk, fee, delay
        self.mkt = Market(bk)
        self.legs = {}
        self.dates = defaultdict(list)
        for (p, sd) in front:
            if sd.weekday() < 5:
                self.dates[p].append(sd)
        for v in self.dates.values():
            v.sort()

    def px(self, sid, T):
        return self.mkt.price(sid, T)

    def ret(self, sid, a, b):
        pa, pb = self.px(sid, a), self.px(sid, b)
        return math.log(pb / pa) if pa == pa and pb == pb else NAN

    def leg(self, prod, sid, t_in, t_out):
        """Long one contract from t_in to t_out: (gross bps, cost bps), or None. Same arithmetic as
        strategies.trade with a positive signal."""
        k = (sid, t_in, t_out)
        if k not in self.legs:
            m, res = self.mkt, None
            if t_out > t_in:
                p_in, p_out = m.price(sid, t_in), m.price(sid, t_out)
                h_in, h_out = m.half_spread_bps(sid, t_in), m.half_spread_bps(sid, t_out)
                notional = p_in * self.cfg[sid]["display"] * MULT.get(prod, NAN)
                if all(x == x for x in (p_in, p_out, h_in, h_out, notional)) and notional > 0:
                    res = (math.log(p_out / p_in) * 1e4, h_in + h_out + 2 * self.fee / notional * 1e4)
            self.legs[k] = res
        return self.legs[k]

    def local_sigma(self, sid, t_end):
        """5-minute volatility (log units) from the 1-second realised variance of the 12 buckets
        ending at t_end; NaN with fewer than 6 usable buckets."""
        vs = []
        for t in range(t_end - 12 * BUCKET, t_end, BUCKET):
            x = self.bk.get((sid, t))
            if x and x[F["n_rv"]] >= 150 and x[F["rv1s"]] == x[F["rv1s"]]:
                vs.append(x[F["rv1s"]])
        if len(vs) < 6:
            return NAN
        v = math.fsum(vs) / len(vs)
        return math.sqrt(v) if v > 0 else NAN

    def depth(self, sid, a, b):
        ds = []
        for t in range(a, b, BUCKET):
            x = self.bk.get((sid, t))
            if x and x[F["d5_s"]] >= 150 and x[F["bd5"]] == x[F["bd5"]] and x[F["ad5"]] == x[F["ad5"]]:
                ds.append((x[F["bd5"]] + x[F["ad5"]]) / 2)
        return math.fsum(ds) / len(ds) if ds else NAN


def one(ctx, key, prod, sd, sid, pos, t_sig, t_in, t_out):
    """A single-product trade record, or None. t_in already includes ctx.delay."""
    lg = ctx.leg(prod, sid, t_in, t_out)
    if lg is None:
        return None
    return (key, prod, sd, t_sig, t_in, t_out, pos, pos * lg[0], lg[1])


# ---------------------------------------------------------------------------------------- families
def open_signal(ctx, sid, o, W, X):
    a, b = o, o + W * 60
    if X == "ret":
        return ctx.ret(sid, a, b)
    buy = sell = ofi = 0.0
    ims = []
    for t in range(a, b, BUCKET):
        x = ctx.bk.get((sid, t))
        if not x:
            continue
        buy += x[F["buy_vol"]] if x[F["buy_vol"]] == x[F["buy_vol"]] else 0
        sell += x[F["sell_vol"]] if x[F["sell_vol"]] == x[F["sell_vol"]] else 0
        ofi += x[F["ofi1"]] if x[F["ofi1"]] == x[F["ofi1"]] else 0
        if x[F["valid_s"]] >= 150 and x[F["imb1"]] == x[F["imb1"]]:
            ims.append(x[F["imb1"]])
    if X == "vimb":
        return (buy - sell) / (buy + sell) if buy + sell > 0 else NAN
    if X == "ofi":
        return ofi
    return math.fsum(ims) / len(ims) if ims else NAN


def strong_cut(h):
    """2/3 quantile of the previous |signal| values; None with fewer than 10."""
    if len(h) < 10:
        return None
    s = sorted(h)
    return s[min(len(s) - 1, (2 * len(s)) // 3)]


def fam_open(ctx):
    hist = defaultdict(lambda: deque(maxlen=20))
    for prod, dates in sorted(ctx.dates.items()):
        for sd in dates:
            sid, win = ctx.front[(prod, sd)], windows(sd)
            for s in SESS:
                o = win[s][0]
                for W in OPEN_W:
                    t_sig = o + W * 60
                    for X in OPEN_X:
                        sig = open_signal(ctx, sid, o, W, X)
                        if not (sig == sig) or sig == 0:
                            continue
                        h = hist[(prod, s, W, X)]
                        cut = strong_cut(h)
                        for filt in OPEN_F:
                            if filt == "strong" and (cut is None or abs(sig) < cut):
                                continue
                            for H in OPEN_H:
                                for d in (1, -1):
                                    r = one(ctx, f"open|{s}|W{W}|{X}|H{H}|{WITH[d]}|{filt}", prod, sd, sid,
                                            d * sgn(sig), t_sig, t_sig + ctx.delay, t_sig + H * 60)
                                    if r:
                                        yield r
                        h.append(abs(sig))


def fam_orb(ctx):
    for prod, dates in sorted(ctx.dates.items()):
        for sd in dates:
            sid, win = ctx.front[(prod, sd)], windows(sd)
            for s in SESS:
                o, end = win[s]
                for W in ORB_W:
                    hi, lo, nb = -math.inf, math.inf, 0
                    for t in range(o, o + W * 60, BUCKET):
                        x = ctx.bk.get((sid, t))
                        if x and x[F["mid_h"]] == x[F["mid_h"]] and x[F["mid_l"]] == x[F["mid_l"]]:
                            hi, lo, nb = max(hi, x[F["mid_h"]]), min(lo, x[F["mid_l"]]), nb + 1
                    if nb < W // 5 - 1 or not hi > lo:
                        continue
                    brk = None
                    for T in range(o + W * 60 + BUCKET, end, BUCKET):
                        p = ctx.px(sid, T)
                        if p == p and (p > hi or p < lo):
                            brk = (T, 1 if p > hi else -1)
                            break
                    if brk is None:
                        continue
                    T, bdir = brk
                    t_in = T + ctx.delay
                    p_in = ctx.px(sid, t_in)
                    if not (p_in == p_in):
                        continue
                    for ex in ORB_EXIT:
                        t_max = min(end, t_in + 3600) if ex == "60" else end
                        for stop in ORB_STOP:
                            for d in (1, -1):
                                pos, t_out = d * bdir, t_max
                                if stop == "range":
                                    lvl = p_in - pos * (hi - lo)
                                    for T2 in range(t_in + BUCKET, t_max, BUCKET):
                                        p2 = ctx.px(sid, T2)
                                        if p2 == p2 and (p2 - lvl) * pos <= 0:
                                            t_out = T2
                                            break
                                key = f"orb|{s}|W{W}|exit{ex}|stop_{stop}|{'break' if d > 0 else 'fade'}"
                                r = one(ctx, key, prod, sd, sid, pos, T, t_in, t_out)
                                if r:
                                    yield r


def fam_intraday(ctx):
    for prod, dates in sorted(ctx.dates.items()):
        ch = int(CLOSE_AFTER_NY_OPEN.get(prod, 6.5) * 3600)
        for sd in dates:
            sid, win, pw = ctx.front[(prod, sd)], windows(sd), windows(prev_bday(sd))
            ny = win["us"][0]
            close, pclose = ny + ch, pw["us"][0] + ch
            sigs = {"pc_o30": (pclose, ny + 1800), "pc_o": (pclose, ny), "o_o60": (ny, ny + 3600),
                    "pc_c60": (pclose, close - 3600)}
            for name, (a, b) in sigs.items():
                r = ctx.ret(sid, a, b)
                if not (r == r) or r == 0:
                    continue
                spans = {"last30": (close - 1800, close), "last60": (close - 3600, close), "next60": (b, b + 3600)}
                for h in INTRA[name]:
                    h0, h1 = spans[h]
                    for d in (1, -1):
                        x = one(ctx, f"intraday|{name}|{h}|{WITH[d]}", prod, sd, sid, d * sgn(r), b,
                                h0 + ctx.delay, h1)
                        if x:
                            yield x


def fam_relay(ctx):
    for prod, dates in sorted(ctx.dates.items()):
        for sd in dates:
            sid, win, pw = ctx.front[(prod, sd)], windows(sd), windows(prev_bday(sd))
            sigs = {"asia>europe": (win["asia"], win["europe"]), "europe>us": (win["europe"], win["us"]),
                    "asia>us": (win["asia"], win["us"]),
                    "asiaeurope>us": ((win["asia"][0], win["europe"][1]), win["us"]),
                    "us>asia": (pw["us"], win["asia"])}
            for name in RELAY:
                (a, b), (c, e) = sigs[name]
                r = ctx.ret(sid, a, b)
                if not (r == r) or r == 0:
                    continue
                ends = {"full": e, "first60": min(e, c + 3600), "first120": min(e, c + 7200)}
                for h in RELAY_H:
                    for d in (1, -1):
                        x = one(ctx, f"relay|{name}|{h}|{WITH[d]}", prod, sd, sid, d * sgn(r), b,
                                c + ctx.delay, ends[h])
                        if x:
                            yield x


def fam_shock(ctx):
    kmin = min(SHOCK_K)
    for prod, dates in sorted(ctx.dates.items()):
        for sd in dates:
            sid, win = ctx.front[(prod, sd)], windows(sd)
            for s in SESS:
                a, end = win[s]
                for L in SHOCK_L:
                    ev = []
                    for T in range(a + L * BUCKET, end - BUCKET + 1, BUCKET):
                        t0 = T - L * BUCKET
                        r = ctx.ret(sid, t0, T)
                        if not (r == r) or r == 0:
                            continue
                        sg = ctx.local_sigma(sid, t0)
                        if not (sg == sg):
                            continue
                        z = r / (sg * math.sqrt(L))
                        if abs(z) < kmin:
                            continue
                        dm, db = ctx.depth(sid, t0, T), ctx.depth(sid, t0 - 12 * BUCKET, t0)
                        ev.append((T, z, dm == dm and db == db and db > 0 and dm < 0.5 * db))
                    for k in SHOCK_K:
                        for filt in SHOCK_F:
                            sel = [(T, z) for T, z, thin in ev if abs(z) >= k and (filt == "all" or thin)]
                            for H in SHOCK_H:
                                busy = -1
                                for T, z in sel:
                                    if T < busy:
                                        continue
                                    t_in, t_out = T + ctx.delay, min(T + H * 60, end)
                                    if t_out <= t_in:
                                        continue
                                    busy = t_out
                                    for d in (1, -1):
                                        x = one(ctx, f"shock|{s}|L{L}|k{k}|{filt}|H{H}|{WITH[d]}", prod, sd,
                                                sid, d * sgn(z), T, t_in, t_out)
                                        if x:
                                            yield x


def fam_pairs(ctx):
    hist = defaultdict(lambda: deque(maxlen=200))
    for A, B in PAIRS:
        if A not in ctx.dates or B not in ctx.dates:
            continue
        unit = f"{A}/{B}"
        for sd in sorted(set(ctx.dates[A]) & set(ctx.dates[B])):
            sa, sb, win = ctx.front[(A, sd)], ctx.front[(B, sd)], windows(sd)
            for s in PAIR_S:
                a, end = win[s]
                for L in PAIR_L:
                    h, ev = hist[(unit, s, L)], []
                    for T in range(a + L * BUCKET, end - BUCKET + 1, BUCKET):
                        t0 = T - L * BUCKET
                        ra, rb = ctx.ret(sa, t0, T), ctx.ret(sb, t0, T)
                        ga, gb = ctx.local_sigma(sa, t0), ctx.local_sigma(sb, t0)
                        if not all(v == v for v in (ra, rb, ga, gb)):
                            continue
                        x = (ra / ga - rb / gb) / math.sqrt(L)
                        if len(h) >= 50:
                            sdv = fast_sd(h)
                            if sdv > 0:
                                ev.append((T, x / sdv))
                        h.append(x)
                    for k in PAIR_K:
                        sel = [(T, z) for T, z in ev if abs(z) >= k]
                        for H in PAIR_H:
                            busy = -1
                            for T, z in sel:
                                if T < busy:
                                    continue
                                t_in, t_out = T + ctx.delay, min(T + H * 60, end)
                                if t_out <= t_in:
                                    continue
                                busy = t_out
                                la, lb = ctx.leg(A, sa, t_in, t_out), ctx.leg(B, sb, t_in, t_out)
                                if la is None or lb is None:
                                    continue
                                for d in (1, -1):
                                    pa = -d * sgn(z)          # position in leg A; leg B is the opposite
                                    key = f"pairs|{s}|L{L}|k{k}|H{H}|{'converge' if d > 0 else 'diverge'}"
                                    yield (key, unit, sd, T, t_in, t_out, pa, pa * (la[0] - lb[0]), la[1] + lb[1])


def fam_drift(ctx):
    for prod, dates in sorted(ctx.dates.items()):
        for sd in dates:
            sid, win = ctx.front[(prod, sd)], windows(sd)
            ldn, (ny0, ny1) = win["europe"][0], win["us"]
            spans = {"asia": win["asia"], "europe": win["europe"], "us": win["us"],
                     "ldn_open": (ldn - 3600, ldn + 3600), "ny_first60": (ny0, ny0 + 3600),
                     "ny_last60": (ny1 - 3600, ny1)}
            for name in DRIFT:
                a, b = spans[name]
                for d in (1, -1):
                    x = one(ctx, f"drift|{name}|{'long' if d > 0 else 'short'}", prod, sd, sid, d, a,
                            a + ctx.delay, b)
                    if x:
                        yield x


GENS = (fam_open, fam_orb, fam_intraday, fam_relay, fam_shock, fam_pairs, fam_drift)


def run_all(ctx, keep=None):
    """acc[rule][unit][date] = [net, gross, cost, trades]; trades[rule] = list of trade records:
    (rule, unit, date, t_sig, t_in, t_out, pos, gross_bps, cost_bps)."""
    acc = defaultdict(lambda: defaultdict(dict))
    trades = defaultdict(list)
    for g in GENS:
        t0 = time.time()
        n = 0
        for r in g(ctx):
            if keep is not None and r[0] not in keep:
                continue
            a = acc[r[0]][r[1]].get(r[2])
            if a is None:
                a = acc[r[0]][r[1]][r[2]] = [0.0, 0.0, 0.0, 0]
            a[0] += r[7] - r[8]
            a[1] += r[7]
            a[2] += r[8]
            a[3] += 1
            trades[r[0]].append(r)
            n += 1
        print(f"  {g.__name__}: {n} trades in {time.time() - t0:.1f}s", file=sys.stderr)
    return acc, trades


# ---------------------------------------------------------------------------------------- portfolios
def class_of(unit):
    return CLASS.get(unit.split("/")[0], "other")


def units_of(fam, ctx):
    if fam == "pairs":
        return [f"{a}/{b}" for a, b in PAIRS if a in ctx.dates and b in ctx.dates]
    return sorted(ctx.dates)


def groups_of(units):
    g = {"ALL": list(units)}
    by = defaultdict(list)
    for u in units:
        by[class_of(u)].append(u)
    for c, us in sorted(by.items()):
        if len(us) >= 2 and len(us) < len(units):
            g[c] = us
    for u in units:
        g[u] = [u]
    return g


def calendar(ctx):
    cal = sorted({sd for (_, sd) in ctx.front if sd.weekday() < 5})
    elig = defaultdict(set)
    for (p, sd) in ctx.front:
        elig[sd].add(p)
    for a, b in PAIRS:
        for sd in cal:
            if a in elig[sd] and b in elig[sd]:
                elig[sd].add(f"{a}/{b}")
    return cal, elig


def build_series(ctx, acc, cal, elig, only=None):
    """(rule, group) -> per calendar date (net, gross, cost, trades) of the equal-weight group."""
    out = {}
    for key, by_unit in acc.items():
        groups = groups_of(units_of(key.split("|")[0], ctx))
        for gname, us in groups.items():
            if only is not None and (key, gname) not in only:
                continue
            per_day = []
            for sd in cal:
                el = [u for u in us if u in elig[sd]]
                vals = [by_unit[u][sd] for u in el if sd in by_unit.get(u, {})]
                n_el = len(el)
                per_day.append((math.fsum(v[0] for v in vals) / n_el if n_el else 0.0,
                                math.fsum(v[1] for v in vals), math.fsum(v[2] for v in vals),
                                sum(v[3] for v in vals)))
            out[(key, gname)] = per_day
    return out


def fstats(xs):
    n = len(xs)
    if n == 0:
        return NAN, NAN, NAN
    m = math.fsum(xs) / n
    if n < 2:
        return m, NAN, NAN
    sd = math.sqrt(math.fsum((x - m) ** 2 for x in xs) / (n - 1))
    return m, sd, (m / (sd / math.sqrt(n)) if sd > 0 else NAN)


def series_stats(per_day, idx):
    xs = [per_day[i][0] for i in idx]
    m, sd, t = fstats(xs)
    ntr = sum(per_day[i][3] for i in idx)
    g = math.fsum(per_day[i][1] for i in idx)
    c = math.fsum(per_day[i][2] for i in idx)
    return dict(n=len(xs), active=sum(1 for i in idx if per_day[i][3] > 0), trades=ntr,
                gross_pt=g / ntr if ntr else NAN, cost_pt=c / ntr if ntr else NAN, net=m, sd=sd, t=t,
                sharpe=m / sd * math.sqrt(252) if sd == sd and sd > 0 else NAN)


def pick(cands, st):
    """The candidate with the largest in-sample t (at least MIN_ACTIVE_IN active in-sample days)."""
    ok = [c for c in cands if st[c]["in"]["active"] >= MIN_ACTIVE_IN and st[c]["in"]["t"] == st[c]["in"]["t"]]
    return max(ok, key=lambda c: st[c]["in"]["t"]) if ok else None


def boot_max_t(xss, B, block=5.0, seed=556):
    """Studentised max |t| over series under the null (each series centred at its own mean),
    from a stationary bootstrap of the common calendar."""
    n = len(xss[0])
    if n < 3:
        return []
    ys, y2s = [], []
    for xs in xss:
        m = math.fsum(xs) / n
        y = [x - m for x in xs]
        ys.append(y)
        y2s.append([v * v for v in y])
    rng, p, out = random.Random(seed), 1.0 / block, []
    for _ in range(B):
        idx, i = [], rng.randrange(n)
        while len(idx) < n:
            idx.append(i)
            i = rng.randrange(n) if rng.random() < p else (i + 1) % n
        get, mx = operator.itemgetter(*idx), 0.0
        for y, y2 in zip(ys, y2s):
            s1, s2 = sum(get(y)), sum(get(y2))
            var = (s2 - s1 * s1 / n) / (n - 1)
            if var > 0:
                tt = abs(s1 / n) / math.sqrt(var / n)
                if tt > mx:
                    mx = tt
        out.append(mx)
    return out


def dsr(xs, srs):
    """Deflated Sharpe ratio of daily series xs given the daily Sharpe ratios of all N trials:
    (DSR, PSR against 0, SR0), all on the daily scale."""
    n = len(xs)
    m, sd, _ = fstats(xs)
    if not (sd == sd and sd > 0) or n < 3:
        return NAN, NAN, NAN
    sr = m / sd
    psd = math.sqrt(math.fsum((x - m) ** 2 for x in xs) / n)
    skew = math.fsum(((x - m) / psd) ** 3 for x in xs) / n
    kurt = math.fsum(((x - m) / psd) ** 4 for x in xs) / n
    den = 1 - skew * sr + (kurt - 1) / 4 * sr * sr
    if den <= 0:
        return NAN, NAN, NAN
    N = len(srs)
    v = statistics.pvariance(srs) if N > 1 else 0.0
    sr0 = math.sqrt(v) * ((1 - EMC) * NORM.inv_cdf(1 - 1 / N) + EMC * NORM.inv_cdf(1 - 1 / (N * math.e))) if N > 1 else 0.0
    z = lambda b: (sr - b) * math.sqrt(n - 1) / math.sqrt(den)   # noqa: E731
    return NORM.cdf(z(sr0)), NORM.cdf(z(0.0)), sr0


# ---------------------------------------------------------------------------------------- analysis
def analyse(ctx, acc, trades, boot, ctx_delay=None):
    cal, elig = calendar(ctx)
    idx = {"all": list(range(len(cal))), "in": [i for i, d in enumerate(cal) if d <= IN_END],
           "out": [i for i, d in enumerate(cal) if d >= OUT_START]}
    series = build_series(ctx, acc, cal, elig)
    st = {k: {s: series_stats(v, ix) for s, ix in idx.items()} for k, v in series.items()}

    # 1. In-sample selection, out-of-sample test.
    sel = []
    for fam in FAMILIES:
        cands = [k for k in series if k[0].split("|")[0] == fam]
        for kind, cs in (("primary", [k for k in cands if k[1] == "ALL"]), ("secondary", cands)):
            c = pick(cs, st)
            if c is None:
                sel.append(dict(kind=kind, family=fam, rule=None, group=None, p=NAN))
                continue
            o = st[c]["out"]
            sel.append(dict(kind=kind, family=fam, rule=c[0], group=c[1], st=st[c],
                            p=1 - NORM.cdf(o["t"]) if o["t"] == o["t"] else 1.0))
    for r, q in zip(sel, bh([r["p"] for r in sel])):
        r["q"] = q
    if ctx_delay is not None:
        keep = {r["rule"] for r in sel if r["rule"]}
        acc_d, _ = run_all(ctx_delay, keep)
        ser_d = build_series(ctx_delay, acc_d, cal, elig, only={(r["rule"], r["group"]) for r in sel if r["rule"]})
        for r in sel:
            if r["rule"]:
                v = ser_d.get((r["rule"], r["group"]))
                r["delay"] = series_stats(v, idx["out"]) if v else None

    # 2. Whole grid, full sample.
    tested = [k for k in series if st[k]["all"]["active"] >= MIN_ACTIVE_ALL and st[k]["all"]["t"] == st[k]["all"]["t"]]
    ps = [2 * (1 - NORM.cdf(abs(st[k]["all"]["t"]))) for k in tested]
    qs = dict(zip(tested, bh(ps)))
    maxes = boot_max_t([[d[0] for d in series[k]] for k in tested], boot) if tested and boot > 0 else []
    prw = {k: (1 + sum(m >= abs(st[k]["all"]["t"]) for m in maxes)) / (len(maxes) + 1) for k in tested} if maxes else {}

    # 3. Deflated Sharpe.
    def daily_sr(k):
        s = st[k]["all"]
        return s["net"] / s["sd"] if s["sd"] == s["sd"] and s["sd"] > 0 else NAN
    defl = {}
    for label, pool in (("best ALL series", [k for k in tested if k[1] == "ALL"]), ("best series overall", tested)):
        pool = [k for k in pool if daily_sr(k) == daily_sr(k)]
        if pool:
            best = max(pool, key=daily_sr)
            d, p0, sr0 = dsr([x[0] for x in series[best]], [daily_sr(k) for k in pool])
            defl[label] = dict(key=best, n=len(pool), sr=daily_sr(best), dsr=d, psr=p0, sr0=sr0)

    # Family overview (ALL portfolios, full sample).
    fam_rows = []
    for fam in FAMILIES:
        ks = [k for k in series if k[1] == "ALL" and k[0].split("|")[0] == fam]
        if not ks:
            continue
        ss = [st[k]["all"] for k in ks]
        ts = [s["t"] for s in ss if s["t"] == s["t"]]
        gp = [s["gross_pt"] for s in ss if s["gross_pt"] == s["gross_pt"]]
        cp = [s["cost_pt"] for s in ss if s["cost_pt"] == s["cost_pt"]]
        fam_rows.append(dict(family=fam, rules=len(ks), pos_net=sum(s["net"] > 0 for s in ss) / len(ss),
                             pos_gross=sum(g > 0 for g in gp) / len(gp) if gp else NAN,
                             med_gross=statistics.median(gp) if gp else NAN,
                             med_cost=statistics.median(cp) if cp else NAN,
                             best_t=max(ts) if ts else NAN, worst_t=min(ts) if ts else NAN))
    return dict(cal=cal, idx=idx, series=series, st=st, sel=sel, tested=tested, q=qs, prw=prw,
                boot=len(maxes), defl=defl, fam=fam_rows, trades=trades)


# ---------------------------------------------------------------------------------------- output
def fmt(v, nd=4):
    if isinstance(v, float):
        return "nan" if v != v else f"{v:.{nd}f}"
    return str(v)


def cell(s, sign=True):
    if not s or s["net"] != s["net"]:
        return "-"
    return f"{s['net']:+.2f} (t {s['t']:.2f})" if sign else f"{s['net']:.2f}"


def write(out, res, fee, n_rules, fallbacks):
    os.makedirs(out, exist_ok=True)
    st, cal = res["st"], res["cal"]
    cols = ["n", "active", "trades", "gross_pt", "cost_pt", "net", "sd", "t", "sharpe"]
    with open(os.path.join(out, "grid.tsv"), "w") as f:
        f.write("\t".join(["family", "rule", "group", "sample"] + cols + ["q_bh", "p_rw"]) + "\n")
        for k in res["series"]:
            for s in ("all", "in", "out"):
                extra = [res["q"].get(k, NAN), res["prw"].get(k, NAN)] if s == "all" else [NAN, NAN]
                f.write("\t".join([k[0].split("|")[0], k[0], k[1], s] + [fmt(st[k][s][c]) for c in cols]
                                  + [fmt(x) for x in extra]) + "\n")
    with open(os.path.join(out, "selected.tsv"), "w") as f:
        f.write("kind\tfamily\trule\tgroup\t" + "\t".join(f"in_{c}" for c in cols) + "\t"
                + "\t".join(f"out_{c}" for c in cols) + "\tp_one_sided\tq_bh\tout_delay_net\tout_delay_t\n")
        for r in res["sel"]:
            if not r["rule"]:
                f.write(f"{r['kind']}\t{r['family']}\t-\t-\n")
                continue
            d = r.get("delay") or {}
            f.write("\t".join([r["kind"], r["family"], r["rule"], r["group"]]
                              + [fmt(r["st"]["in"][c]) for c in cols] + [fmt(r["st"]["out"][c]) for c in cols]
                              + [fmt(r["p"]), fmt(r["q"]), fmt(d.get("net", NAN)), fmt(d.get("t", NAN))]) + "\n")
    keep = {r["rule"] for r in res["sel"] if r["rule"]}
    with open(os.path.join(out, "trades_selected.tsv"), "w") as f:
        f.write("rule\tunit\tsession_date\tt_sig\tt_in\tt_out\tpos\tgross_bps\tcost_bps\tnet_bps\n")
        for k in sorted(keep):
            for r in res["trades"].get(k, []):
                f.write("\t".join([r[0], r[1], r[2].isoformat()] + [str(x) for x in r[3:7]]
                                  + [fmt(r[7]), fmt(r[8]), fmt(r[7] - r[8])]) + "\n")

    n_tr = sum(len(v) for v in res["trades"].values())
    L = ["# Stage 5: strategy and parameter grid (auto-generated by analysis/strategy_grid.py)", "",
         f"{n_rules} rules in 7 families (see the script header for the pre-registered grid); "
         f"{len(res['series'])} rule x group series with trades; {n_tr} trades; fee {fee:.2f} USD per contract "
         f"per side plus half the spread on each leg; {fallbacks} price fallbacks. Calendar: {len(cal)} session "
         f"dates ({len(res['idx']['in'])} in-sample <= 03-07, {len(res['idx']['out'])} out-of-sample >= 03-10). "
         "Net bps per day; a day without a trade counts as 0.", "",
         "## 1. Chosen in-sample, tested out of sample", "",
         "Primary = equal-weight portfolio of all products (pairs for `pairs`); secondary = best group, single "
         "products included. One-sided p for net > 0 out of sample; q = Benjamini-Hochberg over the 14 tests. "
         "'+5 min' = same rule with entry 5 minutes later.", "",
         "| kind | family | rule chosen in-sample | group | in: net (t) | out: net (t) | p | q | out gross / cost per trade | out trades | out, entry +5 min |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in res["sel"]:
        if not r["rule"]:
            L.append(f"| {r['kind']} | {r['family']} | (no rule with {MIN_ACTIVE_IN} active in-sample days) | | | | | | | | |")
            continue
        o = r["st"]["out"]
        gc = f"{o['gross_pt']:+.2f} / {o['cost_pt']:.2f}" if o["trades"] else "-"
        L.append(f"| {r['kind']} | {r['family']} | `{r['rule']}` | {r['group']} | {cell(r['st']['in'])} | {cell(o)} | "
                 f"{r['p']:.3f} | {r['q']:.3f} | {gc} | {o['trades']} | {cell(r.get('delay'))} |")
    L += ["", "## 2. Whole grid, full sample", ""]
    tested = res["tested"]
    if tested:
        qmin = min(res["q"].values())
        L.append(f"{len(tested)} series with at least {MIN_ACTIVE_ALL} active days. Smallest Benjamini-Hochberg q "
                 f"{qmin:.3f}" + (f"; smallest Romano-Wolf adjusted p {min(res['prw'].values()):.3f} "
                                  f"({res['boot']} stationary-bootstrap resamples)." if res["prw"] else "."))
        L += ["", "Largest |t| (all sample):", "",
              "| rule | group | net bps/day | t | in t | out t | trades | gross / cost per trade | q | RW p |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for k in sorted(tested, key=lambda k: -abs(st[k]["all"]["t"]))[:20]:
            a = st[k]["all"]
            L.append(f"| `{k[0]}` | {k[1]} | {a['net']:+.2f} | {a['t']:.2f} | {st[k]['in']['t']:.2f} | "
                     f"{st[k]['out']['t']:.2f} | {a['trades']} | {a['gross_pt']:+.2f} / {a['cost_pt']:.2f} | "
                     f"{res['q'][k]:.3f} | {res['prw'].get(k, NAN):.3f} |")
    L += ["", "## 3. Deflated Sharpe ratio", ""]
    for label, d in res["defl"].items():
        L.append(f"- {label}: `{d['key'][0]}` ({d['key'][1]}), annualised Sharpe {d['sr'] * math.sqrt(252):.2f}; "
                 f"PSR(0) {d['psr']:.3f}; expected best annualised Sharpe of {d['n']} trials with no skill "
                 f"{d['sr0'] * math.sqrt(252):.2f}; DSR {d['dsr']:.3f} (0.95 needed).")
    L += ["", "## 4. Families (equal-weight ALL portfolios, full sample)", "",
          "| family | rules | share net > 0 | share gross > 0 | median gross / trade | median cost / trade | best t | worst t |",
          "|---|---|---|---|---|---|---|---|"]
    for r in res["fam"]:
        L.append(f"| {r['family']} | {r['rules']} | {r['pos_net']:.2f} | {r['pos_gross']:.2f} | {r['med_gross']:+.2f} | "
                 f"{r['med_cost']:.2f} | {r['best_t']:.2f} | {r['worst_t']:.2f} |")
    L += ["", "Read with care: about 60 session dates; products are correlated; the `open` family's out-of-sample "
          "period was seen in Stage 4; costs assume market orders (no passive fills); 4/8 and 4/9 are missing.", ""]
    with open(os.path.join(out, "summary.md"), "w") as f:
        f.write("\n".join(L))


def main():
    a = sys.argv[1:]
    if len(a) not in (4, 5, 6):
        sys.exit(__doc__)
    cfg_path, bkt, front_path, out = a[:4]
    fee = float(a[4]) if len(a) > 4 else 2.50
    boot = int(a[5]) if len(a) > 5 else 999
    t0 = time.time()
    cfg, front = load_config(cfg_path), load_front(front_path)
    bk = load_buckets(bkt, set(front.values()))
    print(f"strategy_grid.py: {len(bk)} buckets loaded in {time.time() - t0:.0f}s", file=sys.stderr)
    ctx = Ctx(cfg, front, bk, fee)
    acc, trades = run_all(ctx)
    res = analyse(ctx, acc, trades, boot, Ctx(cfg, front, bk, fee, delay=DELAY_S))
    write(out, res, fee, len(rule_keys()), ctx.mkt.fallbacks)
    print(f"strategy_grid.py: {len(res['series'])} series, {len(res['tested'])} tested, "
          f"{sum(len(v) for v in trades.values())} trades, {time.time() - t0:.0f}s -> {out}")


if __name__ == "__main__":
    main()
