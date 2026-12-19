#!/usr/bin/env python3
"""Stage 6 queue report from mdp3q output: passive fill rates and markouts (MBO vs L2 models), FIFO and
priority checks, native icebergs, and the stage-5 pairs trades re-run as an execution problem.
Python standard library only.

Usage: python3 analysis/qreport.py --sids SIDS [--sids SIDS2] --front FRONT_TSV --out OUT_DIR
                                   [--pairs-map MAP --grid GRID_TSV] [--grid-skip PROD,...] Q_DIR...

--grid-skip drops the grid phantoms of products whose q pass ran on a partial-day extract (the E-mini RTY
windows around the pairs trades): once the extract ends, the last book stays valid and later phantoms can
never fill. Their pairs requests, FIFO and iceberg statistics are kept.

Grid phantoms (req = -1): a 1-lot order joins the back of the best level every 30 s per side (mdp3q).
- Session from the decision time (clock.session_windows; "other" outside the three windows).
- "known" = the MBO book at the level matched MBP at arrival (known_q0 = mbp_q0, known_n0 = mbp_n0).
- Fill within W s of arrival (W = 1, 10, 60, 300). Markout of a fill in ticks = side * (mid(t) - px)
  at the fill and 0.1, 1, 5, 30, 60 s after; net = markout - one fee (ticks). EV per posted order at
  60 s = P(fill) * mean(net60 | fill), unfilled orders cancelled at no cost.
- Model bias = L2 model minus MBO model (fill rate, mean markout).

q.tsv (per SecurityID and date, summed per product): FIFO violation rate (fills of an order while an order
with an earlier priority at the same price stays unfilled) per level-fill event and per passive volume,
new orders with non-monotone priority, unknown order references, the share of known-order fills that were
aggressor fills or stale (excluded from the passive analysis by mdp3q), iceberg orders and their share of
passive volume. ice.tsv: mid change after a detected iceberg refresh, signed by the iceberg's side.

Pairs (--pairs-map from pairs_req.py): per leg event, implementation shortfall against the mid at the
decision time (bps of the leg's price):
  cross    pay the opposite best at the decision (half spread)
  passive  join the best level; if not filled (MBO model) within W s, cross at the quote W s after arrival
  qi       passive only if side * QI < theta (QI = (bq - aq) / (bq + aq) at the decision), else cross
applied to the RTY leg only or to both legs; W in {10, 30, 60}, theta in {always, 0.5, 0, -0.5}. Gross =
pos * (return of leg A - return of leg B) between the decision mids, bps of one leg's notional; net =
gross - shortfalls - fees of both legs. Variant picked on IS (mean net per trade), tested OOS. Daily
series as stage 5 (sum of the day's trades / eligible units); deflated Sharpe with the stage-5 trial pool
(GRID_TSV: every series with >= 10 active days) plus these variants.
"""
import argparse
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

NS = 10**9
NAN = float("nan")
MODELS = ("mbo", "l2c", "l2p")
FILL_W = (1, 10, 60, 300)
MK = ("", "_100", "_1000", "_5000", "_30000", "_60000")
MK_NAME = ("fill", "0.1s", "1s", "5s", "30s", "60s")
SNAP_S = (1, 5, 10, 30, 60, 120, 300)
IS_END = dt.date(2025, 3, 7)
OOS_START = dt.date(2025, 3, 10)
BIG = 2**62
ORDER = ["ES", "NQ", "RTY", "M2K", "NIY", "ZN", "6E", "6J", "CL", "NG", "GOLD", "GC", "MGC", "SI", "HG"]
PAIR_W = (10, 30, 60)
PAIR_THETA = (None, 0.5, 0.0, -0.5)


def prod_sort(p):
    return (ORDER.index(p) if p in ORDER else 99, p)


def period_of(sd):
    return "IS" if sd <= IS_END else "OOS" if sd >= OOS_START else None


def sess_date(t_ns):
    return dt.datetime.fromtimestamp(t_ns // NS + 7200, dt.timezone.utc).date()


def session_of(t_ns):
    sd = sess_date(t_ns)
    d = dt.datetime.fromtimestamp(t_ns // NS, dt.timezone.utc)
    if d.date() != sd:
        return "other"
    sod = d.hour * 3600 + d.minute * 60 + d.second
    for s, (a, b) in session_windows(sd).items():
        if a <= sod < b:
            return s
    return "other"


def ok(v):
    return 0 < v < BIG


def tstat(xs):
    xs = [x for x in xs if x == x]
    if len(xs) < 3:
        return (statistics.fmean(xs) if xs else NAN), NAN
    m, s = statistics.fmean(xs), statistics.stdev(xs)
    return m, (m / (s / math.sqrt(len(xs))) if s > 0 else NAN)


def read_tsv(path):
    with open(path) as f:
        hdr = f.readline().rstrip("\n").split("\t")
        for line in f:
            yield dict(zip(hdr, line.rstrip("\n").split("\t")))


# ---------- grid phantoms ----------

class Acc:
    __slots__ = ("n", "fill", "reason", "mk", "net60", "jump", "days")

    def __init__(self):
        self.n = 0
        self.fill = [0] * len(FILL_W)
        self.reason = [0, 0, 0, 0]
        self.mk = [[0, 0.0, 0.0] for _ in MK]           # count, sum, sum of squares
        self.net60 = defaultdict(lambda: [0, 0.0])      # sd -> (posted, sum net60 of fills)
        self.jump = 0


def grid_stats(paths, cfg, ticks_by_sid, skip=()):
    acc = defaultdict(Acc)          # (prod, session, model, scope) -> Acc; scope all / known
    n_rej = defaultdict(int)
    n_skip = defaultdict(int)
    for path in paths:
        for r in read_tsv(path):
            if r["req"] != "-1":
                continue
            prod = r["product"]
            if prod in skip:
                n_skip[prod] += 1
                continue
            if r["state"] != "1":
                n_rej[prod] += 1
                continue
            tick = ticks_by_sid.get(int(r["sid"]))
            if not tick:
                continue
            t = int(r["t_dec"])
            sd = sess_date(t)
            ses = session_of(t)
            side = int(r["side"])
            px = int(r["px"])
            known = r["known_q0"] == r["mbp_q0"] and r["known_n0"] == r["mbp_n0"]
            fee_t = cfg["fee_ticks"].get(prod, NAN)
            scopes = ("all", "known") if known else ("all",)
            sess = (ses, "all") if ses != "all" else ("all",)
            for m in MODELS:
                targets = [acc[(prod, s, m, sc)] for sc in scopes for s in sess]
                if r[f"{m}_filled"] != "1":
                    for a in targets:
                        a.n += 1
                        a.net60[sd][0] += 1
                    continue
                dtn = int(r[f"{m}_dt"])
                reason = int(r[f"{m}_reason"])
                jump = m == "mbo" and int(r["mbo_jump"]) > 0
                mks = []
                for suf in MK:
                    v = int(r[f"{m}_mid2{suf}"])
                    mks.append(side * (v / 2 - px) / tick if ok(v) else None)
                net60 = mks[-1] - fee_t if mks[-1] is not None else 0.0
                for a in targets:
                    a.n += 1
                    d = a.net60[sd]
                    d[0] += 1
                    d[1] += net60
                    for i, w in enumerate(FILL_W):
                        if dtn <= w * NS:
                            a.fill[i] += 1
                    a.reason[reason] += 1
                    a.jump += jump
                    for i, x in enumerate(mks):
                        if x is not None:
                            c = a.mk[i]
                            c[0] += 1
                            c[1] += x
                            c[2] += x * x
    return acc, n_rej, n_skip


def grid_rows(acc):
    rows = []
    for (prod, ses, m, scope), a in sorted(acc.items(), key=lambda kv: (prod_sort(kv[0][0]), kv[0][1:])):
        r = dict(prod=prod, session=ses, model=m, scope=scope, n=a.n)
        for i, w in enumerate(FILL_W):
            r[f"pfill_{w}s"] = a.fill[i] / a.n if a.n else NAN
        nf = sum(a.reason)
        for k, name in ((1, "queue"), (2, "through"), (3, "cross")):
            r[f"share_{name}"] = a.reason[k] / nf if nf else NAN
        for i, name in enumerate(MK_NAME):
            c, s, ss = a.mk[i]
            r[f"mk_{name}"] = s / c if c else NAN
            r[f"mk_{name}_se"] = math.sqrt(max(ss / c - (s / c) ** 2, 0) / c) if c > 1 else NAN
        r["jump_share"] = a.jump / nf if nf and m == "mbo" else NAN
        evd = [d[1] / d[0] for d in a.net60.values() if d[0] >= 20]
        r["ev60"], r["ev60_t"] = tstat(evd)
        r["days"] = len(evd)
        rows.append(r)
    return rows


# ---------- q.tsv and ice.tsv ----------

QCOLS = ("n46", "n47", "n48", "new", "upd", "del", "unknown_upd", "unknown_del", "fills_known", "fills_unknown",
         "fifo_levels", "fifo_viol", "fifo_viol_qty", "nonmono_new", "resets", "ice_orders", "ice_vol", "pass_vol",
         "collisions", "live_end", "fills_aggr", "fills_stale", "fills_notrade")


def q_rows(paths, front_sids):
    tot = defaultdict(lambda: defaultdict(float))
    days = defaultdict(set)
    for path in paths:
        for r in read_tsv(path):
            sid = int(r["sid"])
            d = dt.date(int(r["date"][:4]), int(r["date"][4:6]), int(r["date"][6:8]))
            if (r["product"], sid) not in front_sids:
                continue
            for c in QCOLS:
                tot[r["product"]][c] += float(r.get(c) or 0)     # fills_aggr/stale/notrade: absent before the fix
            days[r["product"]].add(d)
    rows = []
    for p in sorted(tot, key=prod_sort):
        t = tot[p]
        nd = len(days[p])
        rows.append(dict(prod=p, dates=nd, msgs=t["n46"] + t["n47"] + t["n48"],
                         fifo_viol_rate=t["fifo_viol"] / t["fifo_levels"] if t["fifo_levels"] else NAN,
                         fifo_viol_vol_share=t["fifo_viol_qty"] / t["pass_vol"] if t["pass_vol"] else NAN,
                         nonmono_share=t["nonmono_new"] / t["new"] if t["new"] else NAN,
                         unknown_share=(t["unknown_upd"] + t["unknown_del"]) / (t["upd"] + t["del"])
                         if t["upd"] + t["del"] else NAN,
                         fills_unknown_share=t["fills_unknown"] / (t["fills_known"] + t["fills_unknown"])
                         if t["fills_known"] + t["fills_unknown"] else NAN,
                         aggr_share=t["fills_aggr"] / t["fills_known"] if t["fills_known"] else NAN,
                         stale_share=(t["fills_stale"] + t["fills_notrade"]) / t["fills_known"] if t["fills_known"] else NAN,
                         ice_per_day=t["ice_orders"] / nd if nd else NAN,
                         ice_vol_share=t["ice_vol"] / t["pass_vol"] if t["pass_vol"] else NAN,
                         resets=t["resets"], collisions=t["collisions"]))
    return rows


def ice_rows(paths, ticks_by_sid):
    acc = defaultdict(lambda: defaultdict(lambda: [[0, 0.0] for _ in range(3)]))
    for path in paths:
        for r in read_tsv(path):
            tick = ticks_by_sid.get(int(r["sid"]))
            m0 = int(r["mid2_0"])
            if not tick or not ok(m0):
                continue
            side = int(r["side"])
            sd = sess_date(int(r["ts"]))
            for i, c in enumerate(("mid2_1s", "mid2_10s", "mid2_60s")):
                v = int(r[c])
                if ok(v):
                    a = acc[r["product"]][sd][i]
                    a[0] += 1
                    a[1] += side * (v - m0) / 2 / tick
    rows = []
    for p in sorted(acc, key=prod_sort):
        r = dict(prod=p, n=sum(d[0][0] for d in acc[p].values()))
        for i, h in enumerate(("1s", "10s", "60s")):
            n = sum(d[i][0] for d in acc[p].values())
            r[f"move_{h}"] = sum(d[i][1] for d in acc[p].values()) / n if n else NAN
            _, r[f"move_{h}_t"] = tstat([d[i][1] / d[i][0] for d in acc[p].values() if d[i][0] >= 5])
        rows.append(r)
    return rows


# ---------- pairs ----------

def leg_costs(r, prod, side, disp, mult):
    """Shortfalls (bps of the decision mid) for every policy element, or None if the decision quote is bad."""
    bid, ask = int(r["dec_bid"]), int(r["dec_ask"])
    if not (ok(bid) and ok(ask)) or ask <= bid:
        return None
    mid = (bid + ask) / 2
    bq, aq = int(r["dec_bq"]), int(r["dec_aq"])
    out = dict(mid=mid, qi=(bq - aq) / (bq + aq) if bq + aq > 0 else 0.0,
               fee=fee_usd(prod) / (mid * 1e-9 * disp * mult) * 1e4)
    opp = ask if side > 0 else bid
    out["cross"] = side * (opp - mid) / mid * 1e4
    act = r["state"] == "1"
    px = int(r["px"]) if act else 0
    filled = act and r["mbo_filled"] == "1"
    dtn = int(r["mbo_dt"]) if act else -1
    out["filled_dt"] = dtn / NS if filled else NAN
    for w in PAIR_W:
        if filled and dtn <= w * NS:
            out[f"pas{w}"] = side * (px - mid) / mid * 1e4
            continue
        v = int(r[f"{'ask' if side > 0 else 'bid'}_{w}s"]) if act else 0
        # no book at arrival, or no quote W s later (run end): cross at the decision instead
        out[f"pas{w}"] = side * (v - mid) / mid * 1e4 if ok(v) else out["cross"]
    return out


def variants():
    vs = [("cross", None, None, None)]
    for legs in ("RTY", "both"):
        for w in PAIR_W:
            for th in PAIR_THETA:
                vs.append((f"{legs}|W{w}|" + ("always" if th is None else f"qi<{th:g}"), legs, w, th))
    return vs


def leg_cost(lc, prod, legs, w, th, side):
    if legs is None or (legs == "RTY" and prod != "RTY"):
        return lc["cross"]
    if th is not None and side * lc["qi"] >= th:
        return lc["cross"]
    return lc[f"pas{w}"]


def pairs(map_path, q_paths, cfg):
    meta = {int(r["req_id"]): r for r in read_tsv(map_path)}
    ph = {}
    for path in q_paths:
        for r in read_tsv(path):
            q = int(r["req"])
            if q >= 0 and q in meta:
                ph[q] = r
    trades = defaultdict(dict)
    for q, m in meta.items():
        trades[int(m["trade"])][q % 4] = (m, ph.get(q))
    VS = variants()
    res, dropped = [], 0
    for n, legs4 in sorted(trades.items()):
        if len(legs4) < 4 or any(v[1] is None for v in legs4.values()):
            dropped += 1
            continue
        m0 = legs4[0][0]
        lc = {}
        bad = False
        for k, (m, r) in legs4.items():
            prod = m["prod"]
            c = leg_costs(r, prod, int(m["side"]), cfg["display"][prod], MULT[prod])
            if c is None:
                bad = True
                break
            lc[k] = (prod, int(m["side"]), c)
        if bad:
            dropped += 1
            continue
        pos = 1.0 if float(m0["pos"]) > 0 else -1.0
        ra = (lc[2][2]["mid"] / lc[0][2]["mid"] - 1) * 1e4
        rb = (lc[3][2]["mid"] / lc[1][2]["mid"] - 1) * 1e4
        gross = pos * (ra - rb)
        fees = sum(lc[k][2]["fee"] for k in range(4))
        rec = dict(trade=n, unit=m0["unit"], sd=dt.date.fromisoformat(m0["session_date"]), gross=gross,
                   s5_gross=float(m0["gross_bps"]), s5_cost=float(m0["cost_bps"]), s5_net=float(m0["net_bps"]),
                   fees=fees, rty_filled=[lc[k][2]["filled_dt"] for k in range(4) if lc[k][0] == "RTY"])
        for name, legs, w, th in VS:
            cost = sum(leg_cost(lc[k][2], lc[k][0], legs, w, th, lc[k][1]) for k in range(4))
            rec[name] = gross - cost - fees
            rec[name + ":cost"] = cost
        res.append(rec)
    return res, VS, dropped


def pairs_report(res, VS, front, grid_path, units):
    from strategy_grid import dsr  # noqa: E402  (stage-5 definition)
    cal = sorted({sd for (p, sd) in front if sd.weekday() < 5})
    thin = {(p, sd) for (p, sd), v in front.items() if v["thin"]}
    rows = []
    sel = [r for r in res if r["unit"] in units]
    series = {}
    for name, *_ in VS:
        rr = dict(variant=name)
        for per in ("IS", "OOS"):
            xs = [r[name] for r in sel if period_of(r["sd"]) == per]
            cs = [r[name + ":cost"] for r in sel if period_of(r["sd"]) == per]
            rr[f"n_{per}"] = len(xs)
            rr[f"net_{per}"], rr[f"t_{per}"] = tstat(xs)
            rr[f"cost_{per}"] = statistics.fmean(cs) if cs else NAN
        day = []
        for sd in cal:
            el = [u for u in units if all((p, sd) in front and (p, sd) not in thin for p in u.split("/"))]
            v = sum(r[name] for r in sel if r["sd"] == sd and r["unit"] in el)
            day.append(v / len(el) if el else 0.0)
        series[name] = day
        m, s = statistics.fmean(day), statistics.stdev(day)
        rr["daily_sr"] = m / s if s > 0 else NAN
        rr["ann_sharpe"] = rr["daily_sr"] * math.sqrt(252) if s > 0 else NAN
        rows.append(rr)
    pick = max(rows[1:], key=lambda r: r["net_IS"] if r["net_IS"] == r["net_IS"] else -1e9)
    pool = []
    if grid_path:
        for g in read_tsv(grid_path):
            if g["sample"] == "all" and float(g["active"]) >= 10:
                net, sd = float(g["net"]), float(g["sd"])
                if sd == sd and sd > 0 and net == net:
                    pool.append(net / sd)
    n5 = len(pool)
    pool += [r["daily_sr"] for r in rows if r["daily_sr"] == r["daily_sr"]]
    d, p0, sr0 = dsr(series[pick["variant"]], pool)
    base = rows[0]
    return rows, dict(pick=pick["variant"], n_stage5=n5, n_new=len(rows), dsr=d, psr=p0, sr0=sr0,
                      sr=pick["daily_sr"], base_sr=base["daily_sr"])


# ---------- main ----------

def fmt(v, nd=4):
    if isinstance(v, float):
        return "nan" if v != v else f"{v:.{nd}g}"
    return str(v)


def write_tsv(path, rows):
    if not rows:
        open(path, "w").close()
        return
    cols = list(rows[0].keys())
    with open(path, "w") as f:
        f.write("\t".join(cols) + "\n")
        for r in rows:
            f.write("\t".join(fmt(r.get(c, ""), 6) for c in cols) + "\n")


def md_table(f, header, rows):
    f.write("| " + " | ".join(header) + " |\n|" + "---|" * len(header) + "\n")
    for r in rows:
        f.write("| " + " | ".join(v if isinstance(v, str) else fmt(v) for v in r) + " |\n")
    f.write("\n")


def load_front(path):
    out = {}
    for r in read_tsv(path):
        out[(r["product"], dt.date.fromisoformat(r["session_date"]))] = dict(sid=int(r["sid"]), thin=r["thin"] == "1")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sids", required=True, action="append")
    ap.add_argument("--front", required=True)
    ap.add_argument("--pairs-map")
    ap.add_argument("--grid")
    ap.add_argument("--grid-skip", default="", help="products whose grid phantoms are ignored (partial-day extracts)")
    ap.add_argument("--out", required=True, dest="out_dir")
    ap.add_argument("q_dirs", nargs="+")
    a = ap.parse_args()
    os.makedirs(a.out_dir, exist_ok=True)
    sids = {}
    for path in a.sids:
        sids.update(load_config(path))
    ticks_by_sid = {sid: c["tick"] * 1e9 for sid, c in sids.items()}
    display = {c["product"]: c["display"] for c in sids.values()}
    tick_usd = {c["product"]: c["tick"] * c["display"] * MULT.get(c["product"], NAN) for c in sids.values()}
    cfg = dict(display=display, fee_ticks={p: fee_usd(p) / v for p, v in tick_usd.items() if v == v and v > 0})
    front = load_front(a.front)
    front_sids = {(p, v["sid"]) for (p, sd), v in front.items()}
    def paths(ext):
        return sorted(p for d in a.q_dirs for p in glob.glob(os.path.join(d, f"*.{ext}.tsv")))
    ph_paths = paths("ph")
    skip = {x for x in a.grid_skip.split(",") if x}
    acc, n_rej, n_skip = grid_stats(ph_paths, cfg, ticks_by_sid, skip)
    grows = grid_rows(acc)
    qrows = q_rows(paths("q"), front_sids)
    irows = ice_rows(paths("ice"), ticks_by_sid)
    write_tsv(os.path.join(a.out_dir, "fills.tsv"), grows)
    write_tsv(os.path.join(a.out_dir, "fifo.tsv"), qrows)
    write_tsv(os.path.join(a.out_dir, "icebergs.tsv"), irows)
    with open(os.path.join(a.out_dir, "summary.md"), "w") as f:
        f.write(f"# Stage 6 queue simulation summary\n\n{len(ph_paths)} dates. Grid phantoms rejected (no valid book): "
                + ", ".join(f"{p} {n}" for p, n in sorted(n_rej.items(), key=lambda kv: prod_sort(kv[0]))) + "\n\n")
        if n_skip:
            f.write("Grid phantoms skipped (partial-day extract, --grid-skip): "
                    + ", ".join(f"{p} {n}" for p, n in sorted(n_skip.items())) + "\n\n")
        g = {(r["prod"], r["session"], r["model"], r["scope"]): r for r in grows}
        prods = sorted({r["prod"] for r in grows}, key=prod_sort)
        f.write("## 1. MBO model, all sessions: fill probability and markouts (ticks, side * (mid - px))\n\n")
        md_table(f, ["prod", "n", "known share", "P fill 1s", "10s", "60s", "300s", "queue/thru/cross", "mk fill",
                     "mk 1s", "mk 5s", "mk 60s (se)", "EV60 net/posted (t)"],
                 [[p, r["n"], g.get((p, "all", "mbo", "known"), {}).get("n", 0) / r["n"], r["pfill_1s"], r["pfill_10s"],
                   r["pfill_60s"], r["pfill_300s"],
                   f"{fmt(r['share_queue'], 2)}/{fmt(r['share_through'], 2)}/{fmt(r['share_cross'], 2)}",
                   r["mk_fill"], r["mk_1s"], r["mk_5s"], f"{fmt(r['mk_60s'], 3)} ({fmt(r['mk_60s_se'], 2)})",
                   f"{fmt(r['ev60'], 3)} ({fmt(r['ev60_t'], 3)})"]
                  for p in prods for r in [g.get((p, "all", "mbo", "all"))] if r])
        f.write("## 2. By session (MBO model): P fill 60 s / mean markout 60 s / EV60\n\n")
        md_table(f, ["prod"] + [s for s in ("asia", "europe", "us")],
                 [[p] + [f"{fmt(r['pfill_60s'], 3)} / {fmt(r['mk_60s'], 3)} / {fmt(r['ev60'], 3)}" if r else "-"
                         for s in ("asia", "europe", "us") for r in [g.get((p, s, "mbo", "all"))]] for p in prods])
        f.write("## 3. L2 models minus MBO (all sessions): fill probability 60 s and markout 60 s of fills\n\n")
        md_table(f, ["prod", "MBO P60", "L2c - MBO", "L2p - MBO", "MBO mk60", "L2c - MBO", "L2p - MBO",
                     "MBO P60 known-only", "L2p - MBO known-only"],
                 [[p, m["pfill_60s"], c["pfill_60s"] - m["pfill_60s"], q["pfill_60s"] - m["pfill_60s"], m["mk_60s"],
                   c["mk_60s"] - m["mk_60s"], q["mk_60s"] - m["mk_60s"],
                   mk.get("pfill_60s", NAN), qk.get("pfill_60s", NAN) - mk.get("pfill_60s", NAN)]
                  for p in prods for m, c, q, mk, qk in [(g.get((p, "all", "mbo", "all")), g.get((p, "all", "l2c", "all")),
                                                          g.get((p, "all", "l2p", "all")),
                                                          g.get((p, "all", "mbo", "known"), {}),
                                                          g.get((p, "all", "l2p", "known"), {}))] if m and c and q])
        f.write("## 4. FIFO, priority and icebergs (front month, per product)\n\n")
        ic = {r["prod"]: r for r in irows}
        md_table(f, ["prod", "dates", "FIFO viol / level-fill", "viol qty / passive vol", "non-monotone new",
                     "unknown refs", "fills unknown", "known fills: aggressor", "known fills: stale/no trade",
                     "icebergs/day", "iceberg vol share", "move 1s (t)", "move 60s (t)"],
                 [[r["prod"], r["dates"], r["fifo_viol_rate"], r["fifo_viol_vol_share"], r["nonmono_share"],
                   r["unknown_share"], r["fills_unknown_share"], r["aggr_share"], r["stale_share"], r["ice_per_day"],
                   r["ice_vol_share"],
                   f"{fmt(ic.get(r['prod'], {}).get('move_1s', NAN), 3)} ({fmt(ic.get(r['prod'], {}).get('move_1s_t', NAN), 3)})",
                   f"{fmt(ic.get(r['prod'], {}).get('move_60s', NAN), 3)} ({fmt(ic.get(r['prod'], {}).get('move_60s_t', NAN), 3)})"]
                  for r in qrows])
        if a.pairs_map:
            res, VS, dropped = pairs(a.pairs_map, ph_paths, cfg)
            write_tsv(os.path.join(a.out_dir, "pairs_trades.tsv"),
                      [{k: v for k, v in r.items() if k != "rty_filled"} for r in res])
            f.write(f"## 5. Pairs convergence as an execution problem ({len(res)} trades, {dropped} dropped)\n\n")
            chk = [(r["gross"] - r["s5_gross"], r["cross:cost"] + r["fees"] - r["s5_cost"]) for r in res]
            if chk:
                f.write(f"Check vs stage 5: mean gross difference {fmt(statistics.fmean(c[0] for c in chk), 3)} bps, "
                        f"mean cost difference (cross at exact quotes - stage 5) {fmt(statistics.fmean(c[1] for c in chk), 3)} bps.\n\n")
            rty = [x for r in res for x in r["rty_filled"]]
            for w in PAIR_W:
                f.write(f"RTY leg passive filled (MBO) within {w} s: "
                        f"{fmt(sum(1 for x in rty if x == x and x <= w) / len(rty) if rty else NAN, 3)}. ")
            f.write("\n\n")
            for label, units in (("ES/RTY + NQ/RTY", ("ES/RTY", "NQ/RTY")), ("all four pairs", ("ES/NQ", "ES/RTY", "GOLD/SI", "NQ/RTY"))):
                rows, dd = pairs_report(res, VS, front, a.grid, units)
                write_tsv(os.path.join(a.out_dir, f"pairs_variants_{len(units)}.tsv"), rows)
                f.write(f"### {label}\n\nNet bps per trade (t over trades); cost = shortfalls of four leg events (fees "
                        "excluded); Sharpe annualised from the daily series.\n\n")
                md_table(f, ["variant", "IS n", "IS cost", "IS net (t)", "OOS n", "OOS cost", "OOS net (t)", "Sharpe"],
                         [[r["variant"], r["n_IS"], r["cost_IS"], f"{fmt(r['net_IS'], 3)} ({fmt(r['t_IS'], 3)})", r["n_OOS"],
                           r["cost_OOS"], f"{fmt(r['net_OOS'], 3)} ({fmt(r['t_OOS'], 3)})", r["ann_sharpe"]] for r in rows])
                f.write(f"IS pick: {dd['pick']}. Deflated Sharpe of the pick over the full sample with "
                        f"{dd['n_stage5']} stage-5 trials + {dd['n_new']} new: DSR {fmt(dd['dsr'], 3)}, PSR(0) "
                        f"{fmt(dd['psr'], 3)}, daily SR {fmt(dd['sr'], 3)} vs SR0 {fmt(dd['sr0'], 3)} "
                        f"(cross-only daily SR {fmt(dd['base_sr'], 3)}).\n\n")
    print(f"qreport: {len(ph_paths)} dates -> {a.out_dir}", file=sys.stderr)


if __name__ == "__main__":
    main()
