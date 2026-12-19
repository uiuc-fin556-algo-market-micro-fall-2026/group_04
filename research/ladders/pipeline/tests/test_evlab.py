#!/usr/bin/env python3
"""Tests of `mdp3book --events` (hand-computed events) and build/evlab (independent Python reference
on a random synthetic event stream).

Run: python3 tests/test_evlab.py   (needs build/mdp3book, build/mdp3x, build/evlab and zstd)
"""
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
from bisect import bisect_right
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_mdp3book as tb  # noqa: E402

ROOT = tb.ROOT
EVLAB = os.path.join(ROOT, "build", "evlab")
EVREC = struct.Struct("<QQqqiiiiiiiiiHHHHBB2x")
NS = 10**9
NULL = 2**63 - 1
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


def read_ev(path):
    data = subprocess.run(["zstd", "-dc", path], capture_output=True, check=True).stdout
    assert len(data) % EVREC.size == 0
    keys = ("ts", "tx", "bid", "ask", "sid", "bq", "aq", "ofi1", "ofi5", "svol", "vol", "bd5", "ad5",
            "bn", "an", "ntr", "nord", "nlev", "valid")
    return [dict(zip(keys, r)) for r in EVREC.iter_unpack(data)]


# ---------- mdp3book --events on a hand-built book ----------
def case_events(root):
    e = tb.Ext(root, "20250203", "000000")
    bids = [(100.00, 10), (99.75, 5), (99.50, 6), (99.25, 2), (99.00, 3), (98.75, 4)]
    asks = [(100.25, 8), (100.50, 4), (100.75, 9), (101.00, 1), (101.25, 2), (101.50, 7)]
    seq, rs = 1, 0

    def nxt():
        nonlocal rs
        rs += 1
        return rs
    for i, (p, q) in enumerate(bids):
        e.b(1.0, seq, 1.0, nxt(), i + 1, 0, "0", p, q)
    for i, (p, q) in enumerate(asks):
        e.b(1.0, seq, 1.0, nxt(), i + 1, 0, "1", p, q)
    seq += 1
    e.b(2.0, seq, 2.0, nxt(), 3, 1, "0", 99.50, 7)                   # deep change only
    seq += 1
    e.tr(3.0, seq, 3.0, nxt(), 100.25, 3, 1)
    e.b(3.0, seq, 3.0, nxt(), 1, 1, "1", 100.25, 5)
    seq += 1
    e.tr(4.0, seq, 4.0, nxt(), 100.00, 2, 2)                          # trade without a book change
    seq += 1
    e.b(5.0, seq, 5.0, nxt(), 1, 1, "0", 100.00, 8)
    seq += 1
    e.tr(6.0, seq, 6.0, nxt(), 100.25, 5, 1)                          # two-level sweep
    e.tr(6.0, seq, 6.0, nxt(), 100.50, 2, 1)
    e.b(6.0, seq, 6.0, nxt(), 1, 2, "1", 100.25, 0)
    e.b(6.0, seq, 6.0, nxt(), 1, 1, "1", 100.50, 2)
    pre = e.write()
    out, _, _ = tb.run([pre], root, "--events")
    ev = read_ev(out + ".ev.zst")
    P = lambda v: int(round(v * NS))  # noqa: E731
    T = lambda v: tb.ns(v)  # noqa: E731
    want = [
        dict(ts=T(1), tx=T(1), bid=P(100), ask=P(100.25), bq=10, aq=8, ofi1=0, ofi5=0, svol=0, vol=0, bd5=26, ad5=24,
             bn=1, an=1, ntr=0, nord=0, nlev=0, valid=1),
        dict(ts=T(3), tx=T(3), bid=P(100), ask=P(100.25), bq=10, aq=5, ofi1=3, ofi5=4, svol=3, vol=3, bd5=27, ad5=21,
             bn=1, an=1, ntr=1, nord=1, nlev=1, valid=1),
        dict(ts=T(4), tx=T(4), bid=P(100), ask=P(100.25), bq=10, aq=5, ofi1=0, ofi5=0, svol=-2, vol=2, bd5=27, ad5=21,
             bn=1, an=1, ntr=1, nord=1, nlev=1, valid=1),
        dict(ts=T(5), tx=T(5), bid=P(100), ask=P(100.25), bq=8, aq=5, ofi1=-2, ofi5=-2, svol=0, vol=0, bd5=25, ad5=21,
             bn=1, an=1, ntr=0, nord=0, nlev=0, valid=1),
        dict(ts=T(6), tx=T(6), bid=P(100), ask=P(100.50), bq=8, aq=2, ofi1=5, ofi5=21, svol=7, vol=7, bd5=25, ad5=21,
             bn=1, an=1, ntr=2, nord=2, nlev=2, valid=1),
    ]
    check("events: count", len(ev), len(want))
    for k, (g, w) in enumerate(zip(ev, want)):
        for f, v in w.items():
            check(f"events[{k}].{f}", g[f], v)
        check(f"events[{k}].sid", g["sid"], tb.SID)


# ---------- evlab on a random event stream ----------
EV_H = [1, 2, 5, 10, 20, 50, 100, 200, 500]
CL = [0] * 8 + [10**6, 10**7, 10**8, 10**9] * 2
CH = [10**8, 5 * 10**8, 10**9, 5 * 10**9, 10**10, 3 * 10**10, 6 * 10**10, 3 * 10**11] + [10**9] * 4 + [10**10] * 4
NF, NB, NC, NEV, NLB = 10, 40, 16, 9, 82


def Tb(x):
    return x / (1 + abs(x))


def bin_of(u):
    return min(NB - 1, max(0, math.floor((u + 1) * 0.5 * NB)))


def lat_bin(lat):
    if lat <= 0:
        return 0
    if lat < 1000:
        return 1
    return min(NLB - 1, max(2, 2 + math.floor(10 * math.log10(lat / 1000.0))))


def gen_series(rng, sid, tick, t0, t1, n, base, lat_scale):
    """Random events: valid quotes on a tick grid with occasional invalid ones."""
    ts = sorted(rng.randint(t0, t1) for _ in range(n))
    out, mid = [], base
    for t in ts:
        r = rng.random()
        if r < 0.3:
            mid += rng.choice((-1, 1))
        sp = 1 if rng.random() < 0.8 else 2
        valid = rng.random() > 0.01
        bidt = mid if sp == 1 else mid - 1
        bid, ask = int(bidt * tick), int((bidt + sp) * tick)
        vol = rng.choice((0, 0, 0, 1, 3, 10))
        svol = vol * rng.choice((-1, 1)) if vol else 0
        lat = int(rng.expovariate(1 / lat_scale)) if rng.random() > 0.01 else -5
        out.append(dict(ts=t, tx=t - lat, bid=bid if valid else NULL, ask=ask if valid else NULL, sid=sid,
                        bq=rng.randint(1, 50), aq=rng.randint(1, 50), ofi1=rng.randint(-20, 20),
                        ofi5=rng.randint(-60, 60), svol=svol, vol=vol, bd5=rng.randint(0, 200),
                        ad5=rng.randint(0, 200), bn=rng.randint(0, 9), an=rng.randint(0, 9), ntr=1 if vol else 0,
                        nord=2 if vol else 0, nlev=rng.choice((1, 1, 2, 3)) if vol else 0, valid=int(valid)))
    return out


def reference(events, cfg, front, day_start, lead):
    """Independent implementation of the evlab statistics. cfg: sid -> (prod, tick mantissa)."""
    by = defaultdict(list)
    for r in events:
        by[r["sid"]].append(r)
    ser = {}
    for sid, rs in by.items():
        tick = cfg[sid][1]
        e = []
        for r in rs:
            v = r["valid"] and r["bid"] != NULL and r["ask"] != NULL
            e.append(dict(r, v=v, mid2=r["bid"] + r["ask"] if v else 0, sp=round((r["ask"] - r["bid"]) / tick) if v else 0))
        ser[sid] = e

    def sd_of(ts):
        return (ts // NS + 7200) // 86400

    def asof(e, t):
        return bisect_right([x["ts"] for x in e], t) - 1

    acc = {}

    def A(prod, sd):
        if (prod, sd) not in acc:
            acc[(prod, sd)] = dict(n=0, smid=0.0, ssp=0.0, nlead=0, zz=[[0.0] * 11 for _ in range(11)],
                                   zy=[[0.0] * 11 for _ in range(25)], yy=[0.0] * 25, bins={}, lat=defaultdict(int),
                                   sp={0: [0.0] * 6, 1: [0.0] * 6}, sw={c: [0.0] * 10 for c in range(4)}, thr=NLB)
        return acc[(prod, sd)]

    day_end = day_start + 86400 * NS
    for sid, e in ser.items():
        prod, tick = cfg[sid]
        for r in e:
            if day_start <= r["ts"] < day_end and front.get((prod, sd_of(r["ts"]))) == sid:
                a = A(prod, sd_of(r["ts"]))
                a["lat"][((r["ts"] // NS) % 86400 // 3600, lat_bin(r["ts"] - r["tx"]))] += 1
    for a in acc.values():
        tot = sum(a["lat"].values())
        cum = 0
        for b in range(NLB):
            cum += sum(v for (h, bb), v in a["lat"].items() if bb == b)
            if tot and cum >= 0.99 * tot:
                a["thr"] = b
                break
    for sid, e in ser.items():
        prod, tick = cfg[sid]
        n = len(e)
        tick2 = 2 * tick
        D, D5, d, d5 = [], [], None, None
        for r in e:
            if r["v"] and r["bq"] + r["aq"] > 0:
                x = (r["bq"] + r["aq"]) * 0.5
                d = x if d is None else d + 1e-3 * (x - d)
            if r["v"] and r["bd5"] + r["ad5"] > 0:
                x = (r["bd5"] + r["ad5"]) * 0.1
                d5 = x if d5 is None else d5 + 1e-3 * (x - d5)
            D.append(d or 0)
            D5.append(d5 if d5 is not None else (d or 0))
        tss = [r["ts"] for r in e]

        def at(t):
            return bisect_right(tss, t) - 1
        for i, r in enumerate(e):
            ts = r["ts"]
            if not (day_start <= ts < day_end) or not r["v"] or r["sp"] < 1 or i < 100:
                continue
            sd = sd_of(ts)
            if front.get((prod, sd)) != sid or i + 500 >= n:
                continue
            j = i + 1
            while j < n and e[j]["v"] and e[j]["mid2"] == r["mid2"]:
                j += 1
            if j >= n or not e[j]["v"]:
                continue
            up = e[j]["mid2"] > r["mid2"]
            if not all(e[i + h]["v"] for h in EV_H):
                continue
            y = [(e[i + h]["mid2"] - r["mid2"]) / tick2 for h in EV_H]
            hs, ok = [], True
            for q in range(NC):
                j1 = i if CL[q] == 0 else at(ts + CL[q])
                j2 = at(ts + CL[q] + CH[q])
                if j1 < 0 or j2 < 0 or not e[j1]["v"] or not e[j2]["v"] or j2 >= n - 1:
                    ok = False
                    break
                y.append((e[j2]["mid2"] - e[j1]["mid2"]) / tick2)
                hs.append(0.5 * (e[j1]["sp"] + e[j2]["sp"]))
            jb = at(ts - NS)
            if not ok or jb < 0 or not e[jb]["v"]:
                continue

            def win(k, key):
                return sum(e[m][key] for m in range(i - k + 1, i + 1))
            Di = D[i] if D[i] > 0 else 1
            D5i = D5[i] if D5[i] > 0 else Di
            x = [(r["bq"] - r["aq"]) / (r["bq"] + r["aq"]),
                 (r["bn"] - r["an"]) / (r["bn"] + r["an"]) if r["bn"] + r["an"] else 0.0,
                 Tb(win(10, "ofi1") / Di), Tb(win(100, "ofi1") / Di), Tb(win(10, "ofi5") / D5i),
                 Tb(win(10, "svol") / Di), Tb(win(100, "svol") / Di),
                 Tb((r["mid2"] - e[jb]["mid2"]) / e[jb]["mid2"] * 1e4), 0.0, 0.0]
            lok = 0
            ls = front.get((lead[prod], sd)) if prod in lead else None
            if ls in ser:
                L = ser[ls]
                lt = [q["ts"] for q in L]
                rr = []
                for back in (NS, NS // 10):
                    a1, a0 = bisect_right(lt, ts) - 1, bisect_right(lt, ts - back) - 1
                    if a1 < 0 or a0 < 0 or not L[a1]["v"] or not L[a0]["v"]:
                        break
                    rr.append((L[a1]["mid2"] - L[a0]["mid2"]) / L[a0]["mid2"] * 1e4)
                if len(rr) == 2:
                    lok = 1
                    x[8], x[9] = Tb(rr[0]), Tb(rr[1])
            a = A(prod, sd)
            z = [1.0] + x
            a["n"] += 1
            a["smid"] += r["mid2"] / tick2
            a["ssp"] += r["sp"]
            a["nlead"] += lok
            for p in range(11):
                for q in range(11):
                    a["zz"][p][q] += z[p] * z[q]
            for l in range(25):
                for p in range(11):
                    a["zy"][l][p] += z[p] * y[l]
                a["yy"][l] += y[l] ** 2
            for f in range(NF):
                B = a["bins"].setdefault((f, bin_of(x[f])), [0.0] * (3 + 3 * NC))
                B[0] += 1
                B[1] += up
                B[2] += not up
                for q in range(NC):
                    B[3 + 3 * q] += y[NEV + q]
                    B[4 + 3 * q] += y[NEV + q] ** 2
                    B[5 + 3 * q] += hs[q]
            g = int(lat_bin(ts - r["tx"]) >= a["thr"])
            dd = (r["svol"] > 0) - (r["svol"] < 0)
            s = a["sp"][g]
            s[0] += 1
            s[1] += abs(y[NEV + 2])
            s[2] += abs(y[NEV + 3])
            if dd:
                s[3] += 1
                s[4] += dd * y[NEV + 2]
                s[5] += dd * y[NEV + 3]
            if dd and r["vol"] > 0 and e[i - 1]["v"]:
                dep = e[i - 1]["aq"] if dd > 0 else e[i - 1]["bq"]
                cls = 3 if r["nlev"] >= 3 else 2 if r["nlev"] == 2 else (1 if 2 * r["vol"] >= dep else 0)
                m0 = dd * (r["mid2"] - e[i - 1]["mid2"]) / tick2
                ms = [m0 + dd * y[NEV + c] for c in (2, 4, 6)]
                w = a["sw"][cls]
                vals = [1, r["vol"], m0, m0 * m0, ms[0], ms[0] ** 2, ms[1], ms[1] ** 2, ms[2], ms[2] ** 2]
                for k2 in range(10):
                    w[k2] += vals[k2]
    return acc


def parse_out(path, prods_rev):
    got = defaultdict(dict)
    for line in open(path):
        f = line.rstrip("\n").split("\t")
        key = (f[2], f[1])
        g = got[key]
        if f[0] == "A":
            g["A"] = [float(v) for v in f[3:]]
        elif f[0] == "ZZ":
            g["zz"] = [float(v) for v in f[3:]]
        elif f[0] == "ZY":
            g.setdefault("zy", {})[int(f[3])] = [float(v) for v in f[4:]]
        elif f[0] == "B":
            g.setdefault("bins", {})[(int(f[3]), int(f[4]))] = [float(v) for v in f[5:]]
        elif f[0] == "L":
            g.setdefault("lat", {})[(int(f[3]), int(f[4]))] = int(f[5])
        elif f[0] == "S":
            g.setdefault("S", {})[int(f[4])] = [int(f[3])] + [float(v) for v in f[5:]]
        elif f[0] == "W":
            g.setdefault("W", {})[int(f[3])] = [float(v) for v in f[4:]]
    return got


def case_evlab(root):
    rng = random.Random(556)
    cfgtxt = "5002 ES ESH5 25 0.01\n4916 ES ESM5 25 0.01\n42288528 NQ NQH5 25 0.01\n"
    cfgp = os.path.join(root, "cfg.txt")
    open(cfgp, "w").write(cfgtxt)
    fr = os.path.join(root, "front.tsv")
    open(fr, "w").write("product\tsession_date\tsid\tcontract\tvolume\tthin\n"
                        "ES\t2025-02-04\t5002\tESH5\t1\t0\nNQ\t2025-02-04\t42288528\tNQH5\t1\t0\n"
                        "ES\t2025-02-05\t4916\tESM5\t1\t0\nNQ\t2025-02-05\t42288528\tNQH5\t1\t1\n")
    day = 20123 * 86400 * NS                       # 2025-02-04 00:00 UTC
    h = 3600 * NS
    ev = (gen_series(rng, 5002, 25e9, day - h // 2, day + 2 * h, 6000, 24000, 20000)
          + gen_series(rng, 5002, 25e9, day + 22 * h, day + 23 * h, 800, 24010, 20000)
          + gen_series(rng, 4916, 25e9, day + 22 * h, day + 23 * h, 1500, 24100, 50000)
          + gen_series(rng, 42288528, 25e9, day - h // 2, day + 2 * h, 9000, 85000, 30000)
          + gen_series(rng, 42288528, 25e9, day + 22 * h, day + 23 * h, 900, 85000, 30000))
    for r in ev:                                   # nanosecond-distinct times inside a SID's own order
        pass
    ev.sort(key=lambda r: (r["ts"], r["sid"]))
    raw = b"".join(EVREC.pack(r["ts"], r["tx"], r["bid"], r["ask"], r["sid"], r["bq"], r["aq"], r["ofi1"], r["ofi5"],
                              r["svol"], r["vol"], r["bd5"], r["ad5"], r["bn"], r["an"], r["ntr"], r["nord"], r["nlev"],
                              r["valid"]) for r in ev)
    evp = os.path.join(root, "x.ev")
    open(evp, "wb").write(raw)
    subprocess.run(["zstd", "-q", "-f", evp], check=True)
    out = os.path.join(root, "evlab.tsv")
    p = subprocess.run([EVLAB, "--cfg", cfgp, "--front", fr, "--date", "20250204", "--ev", evp + ".zst", "--out", out],
                       capture_output=True, text=True)
    if p.returncode:
        print(p.stderr)
        raise SystemExit("evlab failed")
    cfg = {5002: ("ES", 25e9), 4916: ("ES", 25e9), 42288528: ("NQ", 25e9)}
    front = {("ES", 20123): 5002, ("NQ", 20123): 42288528, ("ES", 20124): 4916}
    ref = reference(ev, cfg, front, day, {"ES": "NQ", "NQ": "ES"})
    got = parse_out(out, None)
    import datetime as dt
    for (prod, sd), a in sorted(ref.items()):
        key = (prod, str(dt.date(1970, 1, 1) + dt.timedelta(days=sd)))
        g = got.get(key)
        if not check(f"evlab key {key} present", g is not None, True):
            continue
        print(f"     key {key}: n={a['n']} lead={a['nlead']}")
        check(f"{key} n", g["A"][0], float(a["n"]))
        check(f"{key} smid", g["A"][1], a["smid"])
        check(f"{key} ssp", g["A"][2], a["ssp"])
        check(f"{key} nlead", g["A"][4], float(a["nlead"]))
        check(f"{key} lat", g.get("lat", {}), dict(a["lat"]))
        if a["n"] == 0:
            continue
        zz = [v for row in a["zz"] for v in row]
        check(f"{key} zz", max(abs(u - v) / max(1, abs(v)) for u, v in zip(g["zz"], zz)) < 1e-9, True)
        bad = 0
        for l in range(25):
            for u, v in zip(g["zy"][l], a["zy"][l] + [a["yy"][l]]):
                bad += abs(u - v) > 1e-9 * max(1, abs(v))
        check(f"{key} zy", bad, 0)
        check(f"{key} bin keys", sorted(k for k in g["bins"] if k[0] < NF), sorted(a["bins"]))
        bad = sum(abs(u - v) > 1e-9 * max(1, abs(v)) for k, B in a["bins"].items() for u, v in zip(g["bins"][k], B))
        check(f"{key} bin values", bad, 0)
        for gg in (0, 1):
            s = g["S"][gg]
            check(f"{key} spike thr", s[0], a["thr"])
            bad = sum(abs(u - v) > 1e-9 * max(1, abs(v)) for u, v in zip(s[1:], a["sp"][gg]))
            check(f"{key} spike group {gg}", bad, 0)
        for c in range(4):
            bad = sum(abs(u - v) > 1e-9 * max(1, abs(v)) for u, v in zip(g["W"][c], a["sw"][c]))
            check(f"{key} sweep class {c}", bad, 0)
    check("evlab: thin NQ 02-05 has no key", ("NQ", "2025-02-05") in got, False)
    check("evlab: ES 02-05 (sid 4916) used", got.get(("ES", "2025-02-05"), {}).get("A", [0])[0] > 0, True)
    check("evlab: 5002 events after 22:00 not used for ES 02-05",
          ref[("ES", 20124)]["n"] == got[("ES", "2025-02-05")]["A"][0], True)


def main():
    for b in (tb.BOOK, tb.MDP3X, EVLAB):
        if not os.path.exists(b):
            sys.exit(f"missing {b}: run scripts/build.sh")
    root = tempfile.mkdtemp(prefix="evlab_test_")
    try:
        for sub in ("a", "b"):
            os.makedirs(os.path.join(root, sub))
        case_events(os.path.join(root, "a"))
        case_evlab(os.path.join(root, "b"))
    finally:
        shutil.rmtree(root)
    tb.FAILS.extend([])
    if FAILS or tb.FAILS:
        print(f"\n{len(FAILS) + len(tb.FAILS)} checks failed")
        sys.exit(1)
    print("\nall checks passed")


if __name__ == "__main__":
    main()
