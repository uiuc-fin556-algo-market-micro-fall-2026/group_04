#!/usr/bin/env python3
"""Tests of build/pairlab: a hand-built pair with known answers, and an independent Python reference on random
event streams (two files, a SID repeated in the second file, a TransactTime that goes back, invalid and locked
quotes, ties across legs, two session dates, a tick and display factor that differ between the legs), with and
without a Chicago-time window (--window; one window that crosses the session-date boundary in winter, one
after the March daylight-saving change) and --vecm-only.

Run: python3 tests/test_pairlab.py   (needs build/pairlab and zstd)
"""
import datetime as dt
import os
import random
import struct
import subprocess
import sys
import tempfile
from bisect import bisect_left, bisect_right
from fractions import Fraction
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAIRLAB = os.path.join(ROOT, "build", "pairlab")
EVREC = struct.Struct("<QQqqiiiiiiiiiHHHHBB2x")
NS = 10**9
NULL = 2**63 - 1
HZ = [0, 10**6, 10**7, 10**8, NS, 10 * NS, 60 * NS, 300 * NS]
EQB = [0.2, 0.5, 1, 2, 5, 10, 25]
DURB = [10**3, 10**4, 10**5, 10**6, 10**7, 10**8, NS, 10 * NS]
VGRIDS = [("V", 10**6), ("V", 10**7), ("V", 10**8), ("V", NS), ("U", 10**6), ("U", 10**7)]
STALE = 300 * NS
EPS = 1e-6
FAILS = []


def check(name, got, want, tol=1e-9):
    if isinstance(want, float) or isinstance(got, float):
        ok = abs(got - want) <= tol * max(1.0, abs(want))
    else:
        ok = got == want
    if not ok:
        print(f"FAIL {name}: got {got!r} want {want!r}")
        FAILS.append(name)
    return ok


def close(got, want, tol=1e-9):
    return got is not None and len(got) == len(want) and all(abs(a - b) <= tol * max(1.0, abs(b)) for a, b in zip(got, want))


def check_list(name, got, want):
    if not close(got, want):
        print(f"FAIL {name}: got {got!r} want {want!r}")
        FAILS.append(name)


def rec(sid, tx, bid, ask, bq=10, aq=10, svol=0, vol=0, nlev=0, valid=1):
    return dict(ts=tx, tx=tx, bid=bid, ask=ask, sid=sid, bq=bq, aq=aq, svol=svol, vol=vol, nlev=nlev, valid=valid)


def write_ev(path, recs):
    data = b"".join(EVREC.pack(r["ts"], r["tx"], r["bid"], r["ask"], r["sid"], r["bq"], r["aq"], 0, 0, r["svol"],
                               r["vol"], 0, 0, 1, 1, 1 if r["vol"] else 0, 0, r["nlev"], r["valid"]) for r in recs)
    subprocess.run(["zstd", "-q", "-f", "-o", path], input=data, check=True)


def day_ns(date):
    d = dt.date(int(date[:4]), int(date[4:6]), int(date[6:]))
    return (d - dt.date(1970, 1, 1)).days * 86400 * NS


def sd_str(t):
    return str(dt.date(1970, 1, 1) + dt.timedelta(days=(t // NS + 7200) // 86400))


def run_pairlab(root, pairs_line, date, files, lags, extra=()):
    pp = os.path.join(root, "pairs.tsv")
    with open(pp, "w") as f:
        f.write("# name sidB sidS ratio tickB dispB tickS dispS\n" + pairs_line + "\n")
    paths = []
    for i, recs in enumerate(files):
        p = os.path.join(root, f"f{i}.ev.zst")
        write_ev(p, recs)
        paths.append(p)
    out = os.path.join(root, "out.tsv")
    subprocess.run([PAIRLAB, "--pairs", pp, "--date", date, "--out", out, "--lags", str(lags)] + list(extra) + paths,
                   check=True, capture_output=True)
    rows = {}
    nkey = {"N": 3, "D": 3, "W": 7, "M": 6, "X": 4, "V": 5, "U": 5}
    for line in open(out):
        f = line.rstrip("\n").split("\t")
        k = nkey[f[0]]
        key = tuple(f[:k])
        assert key not in rows, key
        rows[key] = [float(v) for v in f[k:]]
    return rows


# ---------- reference ----------
def chicago_window(date, spec):
    """UTC ns intervals of the Chicago-time window HHMM-HHMM on the local dates around DATE (zoneinfo)."""
    h0, m0, h1, m1 = int(spec[:2]), int(spec[2:4]), int(spec[5:7]), int(spec[7:9])
    tz = ZoneInfo("America/Chicago")
    d = dt.date(int(date[:4]), int(date[4:6]), int(date[6:]))
    out = []
    for k in (-1, 0, 1):
        ld = d + dt.timedelta(days=k)
        a = dt.datetime(ld.year, ld.month, ld.day, h0, m0, tzinfo=tz)
        b = dt.datetime(ld.year, ld.month, ld.day, 0, 0, tzinfo=tz) + dt.timedelta(hours=h1, minutes=m1) \
            if h1 == 24 else dt.datetime(ld.year, ld.month, ld.day, h1, m1, tzinfo=tz)
        out.append((int(a.timestamp()) * NS, int(b.timestamp()) * NS))
    return out


def reference(pair, date, files, L, window=None, vecm_only=False):
    name, sb, ss, ratio, tb, db, ts_, ds = pair
    ds0 = day_ns(date)
    d0, d1 = ds0, ds0 + 86400 * NS
    wins = chicago_window(date, window) if window else None
    inwin = lambda t: wins is None or any(a <= t < b for a, b in wins)  # noqa: E731
    kB = 1e-9 / tb
    kS = 1e-9 * ds / (tb * db)
    ser = {sb: dict(tick=tb * 1e9, file=None, ev=[], back=0, skip=0),
           ss: dict(tick=ts_ * 1e9, file=None, ev=[], back=0, skip=0)}
    for fi, recs in enumerate(files):
        for r in recs:
            s = ser.get(r["sid"])
            if s is None:
                continue
            if s["file"] is None:
                s["file"] = fi
            if s["file"] != fi:
                s["skip"] += 1
                continue
            tx = r["tx"]
            if s["ev"] and tx < s["ev"][-1]["tx"]:
                tx = s["ev"][-1]["tx"]
                s["back"] += 1
            v = bool(r["valid"]) and r["bid"] != NULL and r["ask"] != NULL and r["ask"] > r["bid"]
            s["ev"].append(dict(tx=tx, bid=r["bid"], ask=r["ask"], bq=r["bq"], aq=r["aq"], svol=r["svol"],
                                vol=r["vol"], nlev=r["nlev"], valid=v))
    rows = {}
    rows[("N", date, name)] = [len(ser[sb]["ev"]), len(ser[ss]["ev"]), ser[sb]["back"], ser[ss]["back"],
                               ser[sb]["skip"], ser[ss]["skip"]]

    def mid(e):
        return 0.5 * (float(e["bid"]) + float(e["ask"]))

    def mid2(e):
        return e["bid"] + e["ask"]

    def micro(e):            # (bid * aq + ask * bq) / (bq + aq), exact then rounded once
        bq, aq = e["bq"], e["aq"]
        if bq < 0 or aq < 0 or bq + aq == 0:
            return mid(e)
        return float(Fraction(e["bid"] * aq + e["ask"] * bq, bq + aq))

    inday = lambda t: d0 <= t < d1  # noqa: E731
    # D
    for sid in (sb, ss):
        s = ser[sid]
        e = s["ev"]
        acc = {}
        for i, x in enumerate(e):
            t1 = e[i + 1]["tx"] if i + 1 < len(e) else x["tx"]
            a, b = max(x["tx"], d0), min(t1, d1)
            if b > a and x["valid"]:
                for lo, hi in ([(max(a, wa), min(b, wb)) for wa, wb in wins] if wins else [(a, b)]):
                    if hi <= lo:
                        continue
                    d = acc.setdefault(sd_str(lo), [0] * 7)
                    w = (hi - lo) / NS
                    d[2] += w
                    d[3] += w * (x["ask"] - x["bid"]) / s["tick"]
                    d[4] += w * 0.5 * (x["bq"] + x["aq"])
            if not inday(x["tx"]) or not inwin(x["tx"]):
                continue
            d = acc.setdefault(sd_str(x["tx"]), [0] * 7)
            d[0] += 1
            if i > 0 and x["valid"] and e[i - 1]["valid"] and mid2(x) != mid2(e[i - 1]):
                d[1] += 1
            d[5] += x["vol"]
            if x["svol"] != 0 and x["vol"] > 0:
                d[6] += 1
        for sd, d in acc.items():
            rows[("D", sd, str(sid))] = d

    # W, M
    def cell(key):
        if key not in rows:
            rows[key] = [0.0] * (2 + 5 * len(HZ))
        return rows[key]

    def add(c, a, d, own, oth):
        c[0] += 1
        c[1] += a
        for h in range(len(HZ)):
            so, sy = d * own[h], d * oth[h]
            c[2 + 5 * h] += so
            c[3 + 5 * h] += so * so
            c[4 + 5 * h] += sy
            c[5 + 5 * h] += sy * sy
            c[6 + 5 * h] += so * sy

    def gb_of(g):
        return 0 if g <= -0.5 + EPS else 2 if g >= 0.5 - EPS else 1

    for leg in (0, 1):
        X = ser[ss if leg else sb]["ev"]
        Y = ser[sb if leg else ss]["ev"]
        kx, ky = (kS, kB) if leg else (kB, kS)
        eqd = ratio if leg else 1.0
        xt = [e["tx"] for e in X]
        yt = [e["tx"] for e in Y]
        for i in range(1, len(X)):
            c, pv = X[i], X[i - 1]
            t = c["tx"]
            if not inday(t) or not c["valid"] or not pv["valid"]:
                continue
            aggr = c["svol"] != 0 and c["vol"] > 0
            mchg = mid2(c) != mid2(pv)
            if not (aggr or mchg) or t + HZ[-1] > xt[-1] or t + HZ[-1] > yt[-1]:
                continue
            pb = bisect_left(yt, t) - 1
            if pb < 0 or not Y[pb]["valid"]:
                continue
            ow = [c] + [X[bisect_right(xt, t + h) - 1] for h in HZ[1:]]
            iy = [bisect_right(yt, t + h) - 1 for h in HZ]
            if not all(o["valid"] for o in ow) or any(j < 0 or not Y[j]["valid"] for j in iy):
                continue
            mo0, my0 = mid(pv) * kx, mid(Y[pb]) * ky
            own = [mid(o) * kx - mo0 for o in ow]
            oth = [mid(Y[j]) * ky - my0 for j in iy]
            sd = sd_str(t)
            if aggr:
                d = 1 if c["svol"] > 0 else -1
                dep = pv["aq"] if d > 0 else pv["bq"]
                cls = 3 if c["nlev"] >= 3 else 2 if c["nlev"] == 2 else (1 if 2.0 * c["vol"] >= dep else 0)
                eq = c["vol"] / eqd
                eb = sum(1 for b in EQB if eq >= b)
                add(cell(("W", sd, name, str(leg), str(cls), str(eb), str(gb_of(d * (my0 - mo0))))), eq, d, own, oth)
            if mchg:
                d = 1 if mid2(c) > mid2(pv) else -1
                add(cell(("M", sd, name, str(leg), str(int(aggr)), str(gb_of(d * (my0 - mo0))))), abs(own[0]), d,
                    own, oth)

    # X
    B, S = ser[sb]["ev"], ser[ss]["ev"]
    times = sorted(set(e["tx"] for e in B) | set(e["tx"] for e in S))
    bt, st = [e["tx"] for e in B], [e["tx"] for e in S]
    state = [None, None]
    for t in times:
        ib, is_ = bisect_right(bt, t) - 1, bisect_right(st, t) - 1
        cb = B[ib] if ib >= 0 else None
        cs = S[is_] if is_ >= 0 else None
        g, qq = [-1, -1], [0, 0]
        if cb and cs and cb["valid"] and cs["valid"]:
            g = [float(cs["bid"]) * kS - float(cb["ask"]) * kB, float(cb["bid"]) * kB - float(cs["ask"]) * kS]
            qq = [min(cs["bq"] / ratio, cb["aq"]), min(cs["aq"] / ratio, cb["bq"])]
        for k in (0, 1):
            now = g[k] > EPS
            st_ = state[k]
            if now and st_ is None:
                state[k] = [t, g[k], g[k], qq[k]]
            elif now:
                st_[2] = max(st_[2], g[k])
            elif st_ is not None:
                state[k] = None
                if not inday(st_[0]):
                    continue
                dur = t - st_[0]
                key = ("X", sd_str(st_[0]), name, str(k))
                x = rows.setdefault(key, [0.0] * (5 + len(DURB) + 1))
                x[0] += 1
                x[1] += dur / NS
                x[2] += st_[1]
                x[3] += st_[2]
                x[4] += st_[3]
                x[5 + sum(1 for b in DURB if dur >= b)] += 1

    # V
    P = 2 + 2 * L
    for kind, dtn in VGRIDS:
        px = micro if kind == "U" else mid
        K = (d1 - d0) // dtn
        # grid points can only be usable within STALE after a B event: brute force over those stretches only
        spans = []
        for tb in sorted(bt):
            lo, hi = max(0, -(-(tb - d0) // dtn)), min(K - 1, (tb + STALE - d0) // dtn)
            if lo > hi:
                continue
            if spans and lo <= spans[-1][1] + 1:
                spans[-1][1] = max(spans[-1][1], hi)
            else:
                spans.append([lo, hi])
        ok, pB, pS = {}, {}, {}
        for k in (k for lo, hi in spans for k in range(lo, hi + 1)):
            t = d0 + k * dtn
            ib, is_ = bisect_right(bt, t) - 1, bisect_right(st, t) - 1
            if ib >= 0 and is_ >= 0 and B[ib]["valid"] and S[is_]["valid"] and t - B[ib]["tx"] <= STALE:
                ok[k] = True
                pB[k], pS[k] = px(B[ib]) * kB, px(S[is_]) * kS
        acc = {}
        run = 0
        prev = None
        for k in sorted(ok):
            if prev is not None and k != prev + 1:
                run = 0
            prev = k
            run += 1
            sd = sd_str(d0 + k * dtn)
            a = acc.setdefault(sd, dict(n=0, nz=0, sz=0.0, sz2=0.0, cb=0, cs=0, xx=[[0.0] * P for _ in range(P)],
                                        xy=[[0.0, 0.0] for _ in range(P)], yy=[0.0, 0.0, 0.0]))
            z = pB[k] - pS[k]
            w_ = inwin(d0 + k * dtn)
            if w_:
                a["nz"] += 1
                a["sz"] += z
                a["sz2"] += z * z
            if run >= 2 and w_:
                a["cb"] += pB[k] != pB[k - 1]
                a["cs"] += pS[k] != pS[k - 1]
            if run < L + 2 or not w_:
                continue
            y = (pB[k] - pB[k - 1], pS[k] - pS[k - 1])
            x = [1.0, pB[k - 1] - pS[k - 1]]
            for lag in range(1, L + 1):
                x += [pB[k - lag] - pB[k - lag - 1], pS[k - lag] - pS[k - lag - 1]]
            a["n"] += 1
            for i in range(P):
                for j in range(i, P):
                    a["xx"][i][j] += x[i] * x[j]
                a["xy"][i][0] += x[i] * y[0]
                a["xy"][i][1] += x[i] * y[1]
            a["yy"][0] += y[0] * y[0]
            a["yy"][1] += y[0] * y[1]
            a["yy"][2] += y[1] * y[1]
        for sd, a in acc.items():
            if a["nz"] == 0:
                continue
            vals = [a["n"], a["nz"], a["sz"], a["sz2"], a["cb"], a["cs"]]
            vals += [a["xx"][i][j] for i in range(P) for j in range(i, P)]
            vals += [v for i in range(P) for v in a["xy"][i]]
            vals += a["yy"]
            rows[(kind, sd, name, str(dtn // 10**6), str(L))] = vals
    if vecm_only:
        rows = {k: v for k, v in rows.items() if k[0] not in "WMX"}
    return rows


def compare(tag, got, want):
    check(f"{tag}: row keys", sorted(got), sorted(want))
    for k in sorted(set(got) & set(want)):
        g, w = got[k], want[k]
        if not check(f"{tag}: {k} length", len(g), len(w)):
            continue
        for i, (a, b) in enumerate(zip(g, w)):
            if abs(a - b) > 1e-9 * max(1.0, abs(b)):
                check(f"{tag}: {k}[{i}]", a, float(b))
                break


# ---------- hand case ----------
def hand_case(root):
    date = "20250203"
    d0 = day_ns(date)
    T0 = d0 + 3600 * NS
    P = lambda v: int(round(v * NS))  # noqa: E731  tick 0.25, display factor 1 for both legs
    ms = 10**6
    B = [rec(1, T0, P(100.00), P(100.25)),
         rec(1, T0 + 100 * NS, P(100.25), P(100.50), svol=5, vol=5, nlev=1),
         rec(1, T0 + 500 * NS, P(100.75), P(101.00)),
         rec(1, T0 + 2000 * NS, P(100.75), P(101.00))]
    S = [rec(2, T0 + ms, P(100.00), P(100.25), 50, 50),
         rec(2, T0 + 10 * NS, P(100.25), P(100.50), 50, 50, svol=20, vol=20, nlev=1),
         rec(2, T0 + 15 * NS, P(100.00), P(100.25), 50, 50),
         rec(2, T0 + 100 * NS + 50 * ms, P(100.25), P(100.50), 50, 50),
         rec(2, T0 + 500 * NS + 2 * ms, P(100.75), P(101.00), 50, 50),
         rec(2, T0 + 800 * NS, P(101.25), P(101.50), 50, 50),     # same TransactTime: the book is crossed
         rec(2, T0 + 800 * NS, P(100.75), P(101.00), 50, 50),     # only between the two updates, never at a time
         rec(2, T0 + 2000 * NS, P(100.75), P(101.00), 50, 50)]
    rows = run_pairlab(root, "H 1 2 10 0.25 1 0.25 1", date, [B, S], 2)
    sd = "2025-02-03"

    def sums(key, j):        # j: 0 so, 2 sy
        r = rows.get(key)
        if r is None:
            check(f"hand: row {key} exists", False, True)
            return None
        return [r[2 + 5 * h + j] for h in range(len(HZ))]
    # S buy of 20 lots (2 B contracts) that reverts after 5 s; B never follows within 60 s
    check("hand W S n", rows.get(("W", sd, "H", "1", "0", "4", "1"), [0])[0], 1.0)
    check_list("hand W S own", sums(("W", sd, "H", "1", "0", "4", "1"), 0), [1, 1, 1, 1, 1, 0, 0, 1])
    check_list("hand W S oth", sums(("W", sd, "H", "1", "0", "4", "1"), 2), [0, 0, 0, 0, 0, 0, 0, 1])
    # B buy of 5 lots; S follows after 50 ms
    check_list("hand W B own", sums(("W", sd, "H", "0", "1", "5", "1"), 0), [1] * 8)
    check_list("hand W B oth", sums(("W", sd, "H", "0", "1", "5", "1"), 2), [0, 0, 0, 1, 1, 1, 1, 1])
    # B quote jump of 2 ticks at T0+500 s; S follows after 2 ms
    check_list("hand M B quote own", sums(("M", sd, "H", "0", "0", "1"), 0), [2] * 8)
    check_list("hand M B quote oth", sums(("M", sd, "H", "0", "0", "1"), 2), [0, 0, 2, 2, 2, 2, 2, 2])
    # S catch-up quote changes (gap >= 1/2 B tick toward B): the revert at +15 s, the follow at +100.05 s and
    # +500.002 s, and the second update at +800 s (back by 2 ticks after the first one moved S 2 ticks away)
    r = rows.get(("M", sd, "H", "1", "0", "2"), [0, 0])
    check("hand M S catch-up n", r[0], 4.0)
    check("hand M S catch-up |d|", r[1], 6.0)
    check_list("hand M S catch-up own", sums(("M", sd, "H", "1", "0", "2"), 0), [6, 6, 6, 6, 6, 6, 6, 5])
    check_list("hand M S catch-up oth", sums(("M", sd, "H", "1", "0", "2"), 2), [0, 0, 0, 0, 0, 0, 0, -1])
    # one crossed episode: bid(B) 100.75 > ask(S) 100.50 for 2 ms, 1 tick, min(10, 50 / 10) = 5 B contracts
    check_list("hand X", rows.get(("X", sd, "H", "1")), [1.0, 0.002, 1.0, 1.0, 5.0, 0, 0, 0, 0, 1, 0, 0, 0, 0])
    check("hand X dir 0 absent", ("X", sd, "H", "0") in rows, False)
    check_list("hand D B", rows.get(("D", sd, "1"))[:5], [4.0, 2.0, 2000.0, 2000.0, 20000.0])
    check_list("hand D S vol/aggr", rows.get(("D", sd, "2"))[5:], [20.0, 1.0])
    # equal sizes at the touch on each leg: the microprice is the mid, so the U rows equal the V rows
    for g in ("1", "10"):
        v = rows.get(("V", sd, "H", g, "2"))
        check(f"hand U = V ({g} ms)", v is not None and rows.get(("U", sd, "H", g, "2")) == v, True)


# ---------- random case ----------
def gen_random(rng, date):
    d0 = day_ns(date)
    T0 = d0 + (21 * 3600 + 49 * 60) * NS
    mB = 25 * 10**7                          # B tick 0.25, display factor 1: mantissa 0.25e9
    base = 20000
    B = [rec(101, d0 - 10 * NS, base * mB, (base + 1) * mB, 5, 5)]
    t, k = T0, 0
    for _ in range(4000):
        if rng.random() > 0.05:
            t += int(rng.expovariate(1 / 0.3) * NS) + 1
        if rng.random() < 0.5:
            k += rng.choice((-1, 1))
        sp = 1 if rng.random() < 0.8 else 2
        bid, ask = (base + k) * mB, (base + k + sp) * mB
        if rng.random() < 0.005:
            ask = bid                        # locked: not a valid quote
        vol = rng.randint(1, 40) if rng.random() < 0.3 else 0
        svol = vol * rng.choice((-1, 1))
        nlev = rng.choice((1, 1, 1, 2, 3)) if vol else 0
        valid = 0 if rng.random() < 0.01 else 1
        if not valid and rng.random() < 0.5:
            bid = NULL
        B.append(rec(101, t, bid, ask, rng.randint(1, 50), rng.randint(1, 50), svol, vol, nlev, valid))
    # S: tick 0.5 in display units, raw tick 50, display factor 0.01 (mantissa = price * 1e11)
    bt = [r["tx"] for r in B]
    good = []
    last = None
    for r in B:
        if r["valid"] and r["bid"] != NULL and r["ask"] > r["bid"]:
            last = (r["bid"] + r["ask"]) / 2e9
        good.append(last)
    times = []
    for r in B[1:]:
        if rng.random() < 0.4:
            times.append(r["tx"] if rng.random() < 0.25 else r["tx"] + rng.randint(1, 200 * 10**6))
    while len(times) < 3000:
        times.append(T0 + rng.randint(0, 1400 * NS))
    times.sort()
    S = [rec(202, d0 - 5 * NS, 5000 * 10**11, int(5000.5 * 10**11), 50, 50)]
    for t in times:
        j = bisect_right(bt, t - 50 * 10**6) - 1
        m = good[j] if j >= 0 and good[j] else 5000.0
        c = int(m // 0.5) + rng.choice((0, 0, 0, 1, -1))
        sp = 1 if rng.random() < 0.7 else 2
        bid, ask = c * 5 * 10**10, (c + sp) * 5 * 10**10
        vol = rng.randint(1, 200) if rng.random() < 0.3 else 0
        S.append(rec(202, t, bid, ask, rng.randint(1, 300), rng.randint(1, 300), vol * rng.choice((-1, 1)), vol,
                     rng.choice((1, 1, 2, 3)) if vol else 0, 1))
    S[100]["tx"] = S[99]["tx"] - 30 * NS      # one TransactTime going back
    S[100]["ts"] = S[100]["tx"]
    noise = [rec(303, T0 + i * NS, 10, 20) for i in range(5)]
    dup = [dict(r) for r in B[50:55]]          # B's SID again in the second file: skipped
    f0 = sorted(B + noise, key=lambda r: r["tx"])
    f1 = sorted(S + dup, key=lambda r: r["tx"])
    # keep S's own order (the backwards TransactTime must stay where it is)
    f1 = [r for r in f1 if r["sid"] != 202]
    f1 = S + f1
    return [f0, f1]


def random_case(root, seed):
    rng = random.Random(seed)
    date = "20250203"
    files = gen_random(rng, date)
    pair = ("R", 101, 202, 10.0, 0.25, 1.0, 50.0, 0.01)
    got = run_pairlab(root, "R 101 202 10 0.25 1 50 0.01", date, files, 2)
    want = reference(pair, date, files, 2)
    compare(f"random {seed}", got, want)
    kinds = {k[0] for k in got}
    check(f"random {seed}: row kinds", sorted(kinds), ["D", "M", "N", "U", "V", "W", "X"])
    # the random sizes move the microprice inside the spread: more price changes than the mid
    for g in ("1", "10"):
        chg = {c: [sum(r[j] for k, r in got.items() if k[0] == c and k[3] == g) for j in (4, 5)] for c in "UV"}
        check(f"random {seed}: microprice changes more often ({g} ms)",
              chg["U"][0] > chg["V"][0] > 0 and chg["U"][1] > chg["V"][1] > 0, True)
    sds = {k[1] for k in got if k[0] in "WMVU"}
    check(f"random {seed}: two session dates", sorted(sds), ["2025-02-03", "2025-02-04"])
    n = got[("N", date, "R")]
    check(f"random {seed}: skipped and raised", (n[3], n[4]), (1.0, 5.0))


def window_case(root, seed, date, spec, sds, gap=None):
    """--window against the zoneinfo reference; --vecm-only drops exactly the W, M and X rows. gap = (t0, t1)
    seconds after 00:00 UTC: events in it are dropped, so one quote of each leg spans it."""
    rng = random.Random(seed)
    files = gen_random(rng, date)
    if gap:
        g0, g1 = day_ns(date) + gap[0] * NS, day_ns(date) + gap[1] * NS
        files = [[r for r in f if not g0 <= r["tx"] < g1] for f in files]
    pair = ("R", 101, 202, 10.0, 0.25, 1.0, 50.0, 0.01)
    line = "R 101 202 10 0.25 1 50 0.01"
    tag = f"window {spec} {date}"
    got = run_pairlab(root, line, date, files, 2, ["--window", spec])
    want = reference(pair, date, files, 2, window=spec)
    compare(tag, got, want)
    full = run_pairlab(root, line, date, files, 2)
    for c in "VU":
        nw = sum(r[1] for k, r in got.items() if k[0] == c and k[3] == "1")
        nf = sum(r[1] for k, r in full.items() if k[0] == c and k[3] == "1")
        check(f"{tag}: {c} 1 ms window keeps part of the grid", 0 < nw < nf, True)
    check(f"{tag}: W/M/X rows unchanged by the window", {k: v for k, v in got.items() if k[0] in "WMX"},
          {k: v for k, v in full.items() if k[0] in "WMX"})
    check(f"{tag}: V session dates", sorted({k[1] for k in got if k[0] == "V"}), sds)
    vo = run_pairlab(root, line, date, files, 2, ["--window", spec, "--vecm-only"])
    check(f"{tag}: --vecm-only = window rows without W/M/X", vo, {k: v for k, v in got.items() if k[0] not in "WMX"})
    compare(f"{tag} vecm-only", vo, reference(pair, date, files, 2, window=spec, vecm_only=True))


def window_errors(root):
    for bad in ("0830-0830", "0100-0300", "830-1500", "0830-2401", "0860-1500"):
        r = subprocess.run([PAIRLAB, "--pairs", "x", "--date", "20250203", "--out", os.path.join(root, "o"),
                            "--window", bad, "y"], capture_output=True)
        check(f"--window {bad} rejected", r.returncode != 0 and b"window" in r.stderr, True)


def main():
    with tempfile.TemporaryDirectory() as root:
        hand_case(root)
        for seed in (1, 2):
            random_case(root, seed)
        # winter (CST, UTC-6): 15:55-16:05 Chicago = 21:55-22:05 UTC, across the 22:00 UTC session boundary
        window_case(root, 3, "20250203", "1555-1605", ["2025-02-03", "2025-02-04"])
        # after the 2025-03-09 change (CDT, UTC-5): 16:52-17:00 Chicago = 21:52-22:00 UTC
        window_case(root, 4, "20250310", "1652-1700", ["2025-03-10"])
        # a quote from 21:58 UTC (session date 02-03) to past 22:03 UTC: its window part (from 16:01 CST =
        # 22:01 UTC) belongs to session date 02-04
        window_case(root, 5, "20250203", "1601-1700", ["2025-02-04"], gap=(21 * 3600 + 58 * 60, 22 * 3600 + 3 * 60))
        window_errors(root)
    if FAILS:
        print(f"{len(FAILS)} FAILED")
        sys.exit(1)
    print("all pairlab tests passed")


if __name__ == "__main__":
    main()
