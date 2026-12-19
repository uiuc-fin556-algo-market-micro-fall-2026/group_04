#!/usr/bin/env python3
"""Stage 4: cost-aware backtests of latency-insensitive session strategies (S1, S2).
Python standard library only.

Usage: python3 analysis/strategies.py SIDS_CONFIG ALL_BKT_TSV FRONT_TSV OUTDIR [FEE_USD_PER_SIDE]

Rules are fixed here, before looking at results (see research_plan_alpha.md, section 3).
One trade per strategy, product and session date; front month from clock.py; thin days skipped.
All times are exchange local times mapped to UTC per date (clock.session_windows), so the rules
follow New York and London across the 2025 daylight-saving switches.

  S1a  intraday momentum (Gao, Han, Li & Zhou 2018; Baltussen et al. 2021 for futures):
       signal = return from the previous session date's close to 10:00 New York;
       trade the last 30 minutes before the close in the signal's direction.
       Close (New York time, approximate settlement): equity index 16:00, ZN and FX 15:00,
       CL and NG 14:30, metals 13:30.
  S1b  session relay: signal = return over the previous session (asia, or europe);
       trade the next session (europe, or us) from its start to its end.
  S2   opening order flow, at the asia (Tokyo 09:00), europe (London 08:00) and us (New York 09:30)
       opens: signal = aggressor volume imbalance (S2v) or summed best-level OFI (S2o) over the
       first 15 minutes; trade from open + 15 min to open + 60 min.

Prices: the price at time T is the mid at the end of the 5-minute bucket that ends at T
(mid_c of bucket T - 300 s). If that bucket has no quote, the first mid of the bucket starting
at T is used instead (later, never earlier, than T) and counted as a fallback.
Costs per trade: half the time-weighted relative spread of the bucket in which each leg trades
(entry and exit, i.e. crossing the spread both ways with a market order), plus the fee
2 * FEE_USD_PER_SIDE / notional. Default fee 2.50 USD per contract per side (all-in retail estimate:
exchange, clearing, NFA and broker). Notional = price * display factor * multiplier (* USD/JPY for NIY).
GOLD assumes the full-size GC multiplier (100 oz); if those IDs are MGC (10 oz) its fee in bps is 10x.

Outputs in OUTDIR: trades.tsv (every trade), summary.tsv (per strategy, product, sample),
summary.md. Samples: all; in = session dates up to 03-07; out = from 03-10 (spans the DST mismatch
and the April tariff shock).
"""
import csv
import datetime as dt
import math
import os
import statistics
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from clock import load_config, session_windows  # noqa: E402

NORM = statistics.NormalDist()
NAN = float("nan")
BUCKET = 300
IN_END = dt.date(2025, 3, 7)
OUT_START = dt.date(2025, 3, 10)
USDJPY = 1 / 150.0                       # NIY notional conversion (approximate, fees only)
MULT = {"ES": 50, "NQ": 20, "RTY": 50, "NIY": 500 * USDJPY, "ZN": 1000, "CL": 1000, "NG": 10000,
        "GOLD": 100, "SI": 5000, "HG": 25000, "6E": 125000, "6J": 12500000}
# ZN is quoted in points of par: 1 point = USD 1000 per contract.
CLOSE_AFTER_NY_OPEN = {"ES": 6.5, "NQ": 6.5, "RTY": 6.5, "NIY": 6.5, "ZN": 5.5, "6E": 5.5, "6J": 5.5,
                       "CL": 5.0, "NG": 5.0, "GOLD": 4.0, "SI": 4.0, "HG": 4.0}
STRATS = ("S1a", "S1b_asia_europe", "S1b_europe_us", "S2v_asia", "S2v_europe", "S2v_us",
          "S2o_asia", "S2o_europe", "S2o_us")


def utc0(d):
    return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp())


def fnum(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else NAN
    except (TypeError, ValueError):
        return NAN


def load_front(path):
    front = {}
    with open(path) as f:
        r = csv.DictReader(f, delimiter="\t")
        for row in r:
            if row["thin"] == "0":
                front[(row["product"], dt.date.fromisoformat(row["session_date"]))] = int(row["sid"])
    return front


def load_buckets(path, sids):
    """(sid, t) -> (valid_s, rspread_bps, mid_o, mid_c, buy_vol, sell_vol, ofi1)."""
    out = {}
    with open(path) as f:
        r = csv.reader(f, delimiter="\t")
        hdr = next(r)
        ix = {k: hdr.index(k) for k in ("t", "sid", "valid_s", "rspread_bps", "mid_o", "mid_c",
                                        "buy_vol", "sell_vol", "ofi1")}
        for row in r:
            if not row or row[0] == "t":
                continue
            sid = int(row[ix["sid"]])
            if sid not in sids:
                continue
            out[(sid, int(float(row[ix["t"]])))] = tuple(fnum(row[ix[k]]) for k in
                                                         ("valid_s", "rspread_bps", "mid_o", "mid_c",
                                                          "buy_vol", "sell_vol", "ofi1"))
    return out


class Market:
    def __init__(self, bk):
        self.bk = bk
        self.fallbacks = 0

    def price(self, sid, T):
        b = self.bk.get((sid, T - BUCKET))
        if b and b[0] > 0 and b[3] == b[3] and b[3] > 0:
            return b[3]
        b = self.bk.get((sid, T))
        if b and b[0] > 0 and b[2] == b[2] and b[2] > 0:
            self.fallbacks += 1
            return b[2]
        return NAN

    def half_spread_bps(self, sid, T):
        for t in (T, T - BUCKET):
            b = self.bk.get((sid, t))
            if b and b[0] >= 150 and b[1] == b[1]:
                return b[1] / 2
        return NAN

    def flow(self, sid, a, b):
        buy = sell = ofi = 0.0
        for t in range(a, b, BUCKET):
            x = self.bk.get((sid, t))
            if x:
                buy += x[4] if x[4] == x[4] else 0
                sell += x[5] if x[5] == x[5] else 0
                ofi += x[6] if x[6] == x[6] else 0
        return buy, sell, ofi


def trade(mkt, cfg, fee_side, strat, prod, sd, sid, signal, t_in, t_out):
    """One trade in the direction of the signal; None if no signal or no prices."""
    if not (signal == signal) or signal == 0:
        return None
    p_in, p_out = mkt.price(sid, t_in), mkt.price(sid, t_out)
    h_in, h_out = mkt.half_spread_bps(sid, t_in), mkt.half_spread_bps(sid, t_out)
    if not all(x == x for x in (p_in, p_out, h_in, h_out)):
        return None
    pos = 1 if signal > 0 else -1
    gross = pos * math.log(p_out / p_in) * 1e4
    notional = p_in * cfg[sid]["display"] * MULT.get(prod, NAN)
    fee = 2 * fee_side / notional * 1e4 if notional == notional and notional > 0 else NAN
    cost = h_in + h_out + fee
    return dict(strategy=strat, product=prod, session_date=sd.isoformat(), t_in=t_in, t_out=t_out,
                signal=signal, pos=pos, gross_bps=gross, spread_bps=h_in + h_out, fee_bps=fee,
                net_bps=gross - cost, notional=notional)


def run(cfg, front, mkt, fee_side):
    trades, skipped = [], defaultdict(int)
    by_prod = defaultdict(list)
    for (prod, sd) in front:
        by_prod[prod].append(sd)
    for prod, dates in sorted(by_prod.items()):
        dates.sort()
        for k, sd in enumerate(dates):
            if sd.weekday() >= 5:
                continue
            sid = front[(prod, sd)]
            base = utc0(sd)
            w = session_windows(sd)
            ny_open = base + w["us"][0]
            close = ny_open + int(CLOSE_AFTER_NY_OPEN.get(prod, 6.5) * 3600)
            todo = []
            # S1a: previous session date's close -> 10:00 New York; trade the last 30 min.
            if k > 0:
                prev = dates[k - 1]
                prev_close = utc0(prev) + session_windows(prev)["us"][0] + int(CLOSE_AFTER_NY_OPEN.get(prod, 6.5) * 3600)
                p0, p1 = mkt.price(sid, prev_close), mkt.price(sid, ny_open + 1800)
                sig = math.log(p1 / p0) if p0 == p0 and p1 == p1 else NAN
                todo.append(("S1a", sig, close - 1800, close))
            # S1b: session relay.
            for (a_s, b_s, name) in (("asia", "europe", "S1b_asia_europe"), ("europe", "us", "S1b_europe_us")):
                pa, pb = mkt.price(sid, base + w[a_s][0]), mkt.price(sid, base + w[a_s][1])
                sig = math.log(pb / pa) if pa == pa and pb == pb else NAN
                todo.append((name, sig, base + w[b_s][0], base + w[b_s][1]))
            # S2: opening order flow.
            for s in ("asia", "europe", "us"):
                o = base + w[s][0]
                buy, sell, ofi = mkt.flow(sid, o, o + 900)
                imb = (buy - sell) / (buy + sell) if buy + sell > 0 else NAN
                todo.append((f"S2v_{s}", imb, o + 900, o + 3600))
                todo.append((f"S2o_{s}", ofi, o + 900, o + 3600))
            for name, sig, t_in, t_out in todo:
                tr = trade(mkt, cfg, fee_side, name, prod, sd, sid, sig, t_in, t_out)
                if tr is None:
                    skipped[name] += 1
                else:
                    trades.append(tr)
    return trades, skipped


def stats(xs, per_year=252):
    n = len(xs)
    if n < 2:
        return dict(n=n, mean=xs[0] if xs else NAN, sd=NAN, t=NAN, p=NAN, hit=NAN, sharpe=NAN)
    m, sd = statistics.fmean(xs), statistics.stdev(xs)
    t = m / (sd / math.sqrt(n)) if sd > 0 else NAN
    p = 2 * (1 - NORM.cdf(abs(t))) if t == t else NAN
    return dict(n=n, mean=m, sd=sd, t=t, p=p, hit=sum(x > 0 for x in xs) / n,
                sharpe=m / sd * math.sqrt(per_year) if sd > 0 else NAN)


def sample_of(sd):
    out = ["all"]
    if sd <= IN_END:
        out.append("in")
    elif sd >= OUT_START:
        out.append("out")
    return out


def bh(ps):
    """Benjamini-Hochberg q-values for a list of p-values (NaN kept)."""
    idx = sorted((p, i) for i, p in enumerate(ps) if p == p)
    q = [NAN] * len(ps)
    m, prev = len(idx), 1.0
    for rank in range(m, 0, -1):
        p, i = idx[rank - 1]
        prev = min(prev, p * m / rank)
        q[i] = prev
    return q


def summarize(trades):
    rows = []
    groups = defaultdict(list)
    port = defaultdict(lambda: defaultdict(list))      # (strategy, sample) -> date -> nets
    for tr in trades:
        sd = dt.date.fromisoformat(tr["session_date"])
        for s in sample_of(sd):
            groups[(tr["strategy"], tr["product"], s)].append(tr)
            port[(tr["strategy"], s)][sd].append(tr["net_bps"])
    for (strat, prod, s), trs in sorted(groups.items()):
        st = stats([t["net_bps"] for t in trs])
        rows.append(dict(strategy=strat, product=prod, sample=s, n=st["n"],
                         gross_bps=statistics.fmean(t["gross_bps"] for t in trs),
                         cost_bps=statistics.fmean(t["spread_bps"] + t["fee_bps"] for t in trs),
                         net_bps=st["mean"], sd_bps=st["sd"], t=st["t"], p=st["p"], hit=st["hit"],
                         sharpe_ann=st["sharpe"]))
    for (strat, s), by_day in sorted(port.items()):
        daily = [statistics.fmean(v) for _, v in sorted(by_day.items())]
        st = stats(daily)
        gr = [t for t in trades if t["strategy"] == strat and s in sample_of(dt.date.fromisoformat(t["session_date"]))]
        rows.append(dict(strategy=strat, product="ALL_EW", sample=s, n=st["n"],
                         gross_bps=statistics.fmean(t["gross_bps"] for t in gr),
                         cost_bps=statistics.fmean(t["spread_bps"] + t["fee_bps"] for t in gr),
                         net_bps=st["mean"], sd_bps=st["sd"], t=st["t"], p=st["p"], hit=st["hit"],
                         sharpe_ann=st["sharpe"]))
    alls = [r for r in rows if r["sample"] == "all"]
    for r, q in zip(alls, bh([r["p"] for r in alls])):
        r["q_bh_all"] = q
    return rows


def ic_rows(trades):
    """Correlation of signal and gross return per strategy and product (all sample)."""
    g = defaultdict(list)
    for t in trades:
        g[(t["strategy"], t["product"])].append((t["signal"], t["pos"] * t["gross_bps"]))
    out = {}
    for k, v in g.items():
        if len(v) >= 5:
            xs, ys = zip(*v)
            try:
                out[k] = statistics.correlation(xs, ys)
            except statistics.StatisticsError:
                out[k] = NAN
    return out


def fmt(v):
    if isinstance(v, float):
        return "nan" if v != v else f"{v:.4f}"
    return str(v)


def write(out, trades, rows, skipped, fallbacks, fee_side):
    os.makedirs(out, exist_ok=True)
    cols = ["strategy", "product", "session_date", "t_in", "t_out", "signal", "pos", "gross_bps",
            "spread_bps", "fee_bps", "net_bps", "notional"]
    with open(os.path.join(out, "trades.tsv"), "w") as f:
        f.write("\t".join(cols) + "\n")
        for t in trades:
            f.write("\t".join(fmt(t[c]) if c != "signal" else f"{t[c]:.6g}" for c in cols) + "\n")
    ic = ic_rows(trades)
    cols = ["strategy", "product", "sample", "n", "gross_bps", "cost_bps", "net_bps", "sd_bps", "t", "p",
            "q_bh_all", "hit", "sharpe_ann", "ic"]
    with open(os.path.join(out, "summary.tsv"), "w") as f:
        f.write("\t".join(cols) + "\n")
        for r in rows:
            r["ic"] = ic.get((r["strategy"], r["product"]), NAN) if r["sample"] == "all" else NAN
            f.write("\t".join(fmt(r.get(c, NAN)) for c in cols) + "\n")
    with open(os.path.join(out, "summary.md"), "w") as f:
        f.write("# Stage 4: session strategies, cost-aware backtest (auto-generated by analysis/strategies.py)\n\n")
        f.write(f"Fee {fee_side:.2f} USD per contract per side; spread crossed on entry and exit; "
                f"{len(trades)} trades; {fallbacks} price fallbacks; skipped (no signal or price): "
                + ", ".join(f"{k} {v}" for k, v in sorted(skipped.items())) + ".\n\n")
        f.write("Equal-weight portfolio across products, net bps per day (t, annualized Sharpe):\n\n")
        f.write("| strategy | all | in (<= 03-07) | out (>= 03-10) | gross / cost (all) |\n|---|---|---|---|---|\n")
        ew = {(r["strategy"], r["sample"]): r for r in rows if r["product"] == "ALL_EW"}
        for s in STRATS:
            cells = []
            for smp in ("all", "in", "out"):
                r = ew.get((s, smp))
                cells.append(f"{r['net_bps']:+.2f} (t {r['t']:.2f}, SR {r['sharpe_ann']:.2f}, n {r['n']})" if r else "-")
            r = ew.get((s, "all"))
            gc = f"{r['gross_bps']:+.2f} / {r['cost_bps']:.2f}" if r else "-"
            f.write(f"| {s} | " + " | ".join(cells) + f" | {gc} |\n")
        best = sorted((r for r in rows if r["sample"] == "all" and r["product"] != "ALL_EW" and r["t"] == r["t"]),
                      key=lambda r: -abs(r["t"]))[:12]
        f.write("\nLargest |t| by strategy and product (all sample; q = Benjamini-Hochberg over all tests):\n\n")
        f.write("| strategy | product | n | net bps | t | q | out-of-sample net bps |\n|---|---|---|---|---|---|---|\n")
        oos = {(r["strategy"], r["product"]): r for r in rows if r["sample"] == "out"}
        for r in best:
            o = oos.get((r["strategy"], r["product"]))
            oc = f"{o['net_bps']:+.2f} (t {o['t']:.2f}, n {o['n']})" if o else "-"
            f.write(f"| {r['strategy']} | {r['product']} | {r['n']} | {r['net_bps']:+.2f} | {r['t']:.2f} | "
                    f"{r.get('q_bh_all', NAN):.3f} | {oc} |\n")
        f.write("\nCost sanity check (median over trades): notional USD per contract, fee bps, spread bps round trip:\n\n")
        f.write("| product | notional | fee bps | spread bps |\n|---|---|---|---|\n")
        by = defaultdict(list)
        for t in trades:
            by[t["product"]].append(t)
        for p, ts in sorted(by.items()):
            f.write(f"| {p} | {statistics.median(t['notional'] for t in ts):,.0f} | "
                    f"{statistics.median(t['fee_bps'] for t in ts):.3f} | "
                    f"{statistics.median(t['spread_bps'] for t in ts):.3f} |\n")
        f.write("\nRead with care: one trade per day per product over about 62 session dates, so only large "
                "effects can be significant; the products are correlated (four equity indices).\n")


def main():
    if len(sys.argv) not in (5, 6):
        sys.exit(__doc__)
    cfg_path, bkt, front_path, out = sys.argv[1:5]
    fee_side = float(sys.argv[5]) if len(sys.argv) == 6 else 2.50
    cfg = load_config(cfg_path)
    front = load_front(front_path)
    mkt = Market(load_buckets(bkt, set(front.values())))
    trades, skipped = run(cfg, front, mkt, fee_side)
    rows = summarize(trades)
    write(out, trades, rows, skipped, mkt.fallbacks, fee_side)
    print(f"strategies.py: {len(trades)} trades, {mkt.fallbacks} price fallbacks -> {out}")


if __name__ == "__main__":
    main()
