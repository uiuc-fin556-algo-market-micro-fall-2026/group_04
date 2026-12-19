#!/usr/bin/env python3
"""Stage 2: liquidity clocks, session comparison, DST natural experiment and a daily panel,
computed from mdp3book bucket metrics. Python standard library only (the course VM has no numpy).

Usage: python3 analysis/clock.py SIDS_CONFIG ALL_BKT_TSV OUTDIR

Definitions
- Session date: the CME trading day, = UTC date of (t + 2 h); Sunday-evening opens belong to Monday.
  Only Monday-Friday session dates are used.
- Front month: per product and session date, the SecurityID with the most traded volume.
  The four gold IDs (GC or MGC, unresolved) form one product, GOLD.
- Thin days (front volume < 20% of the product's median, e.g. holidays) are listed but excluded.
- Periods (session date): pre <= 03-07 (US and UK on standard time), mismatch 03-10..03-28 (US on
  daylight time, UK not), post >= 03-31 (both on daylight time); shock 04-03..04-09 (tariff shock).
- Sessions in exchange local time, mapped to UTC per date: asia = Tokyo 09:00-15:00 (00:00-06:00
  UTC); europe = London 08:00 to New York 09:30; us = New York 09:30-16:00.
- A 5-minute bucket enters spread / depth averages only with at least 150 s of valid quote.

Outputs in OUTDIR: front.tsv, daily.tsv, clock.tsv, session_daily.tsv, session_summary.tsv,
session_tests.tsv, dst_tests.tsv, summary.md
"""
import csv
import datetime as dt
import math
import os
import statistics
import sys
from collections import defaultdict

NAN = float("nan")
NORM = statistics.NormalDist()
US_DST = dt.date(2025, 3, 10)      # first session date with New York on daylight time
UK_DST = dt.date(2025, 3, 31)      # first session date with London on daylight time
SHOCK = (dt.date(2025, 4, 3), dt.date(2025, 4, 9))
PERIODS = ("all", "pre", "mismatch", "post", "shock")
SESSIONS = ("asia", "europe", "us")
MIN_VALID_S = 150.0
METRICS = ("rspread_bps", "spread_ticks", "depth1", "depth5", "imb1", "vol", "n_trd", "n_upd",
           "rvol_bps", "es_bps", "rs60_bps", "pi60_bps")


def load_config(path):
    cfg = {}
    with open(path) as f:
        for line in f:
            p = line.split()
            if not p or p[0].startswith("#"):
                continue
            sid, group, contract, tick, disp = int(p[0]), p[1], p[2], float(p[3]), float(p[4])
            product = "GOLD" if contract.endswith("?") else contract[:-2]
            cfg[sid] = dict(group=group, contract=contract, tick=tick, display=disp, product=product)
    return cfg


def fnum(v):
    try:
        return float(v)
    except ValueError:
        return NAN


def session_date(t):
    return dt.datetime.fromtimestamp(t + 7200, dt.timezone.utc).date()


def periods_of(sd):
    out = ["all"]
    if sd < dt.date(2025, 3, 8):
        out.append("pre")
    elif US_DST <= sd < dt.date(2025, 3, 29):
        out.append("mismatch")
    elif sd >= UK_DST:
        out.append("post")
    if SHOCK[0] <= sd <= SHOCK[1]:
        out.append("shock")
    return out


def session_windows(sd):
    """UTC [start, end) seconds-of-day on calendar date sd for each session."""
    ny = 13.5 if sd >= US_DST else 14.5            # 09:30 New York in UTC hours
    ldn = 7.0 if sd >= UK_DST else 8.0             # 08:00 London in UTC hours
    return {"asia": (0, 6 * 3600), "europe": (int(ldn * 3600), int(ny * 3600)),
            "us": (int(ny * 3600), int((ny + 6.5) * 3600))}


def mean_se(xs):
    xs = [x for x in xs if not math.isnan(x)]
    n = len(xs)
    if n == 0:
        return NAN, NAN, 0
    m = sum(xs) / n
    se = statistics.stdev(xs) / math.sqrt(n) if n > 1 else NAN
    return m, se, n


def bucket_values(r, tick):
    """Per-bucket metrics; NaN where not measurable."""
    ok = r["valid_s"] >= MIN_VALID_S
    v = dict(
        rspread_bps=r["rspread_bps"] if ok else NAN,
        spread_ticks=r["spread"] / tick if ok else NAN,
        depth1=(r["bq1"] + r["aq1"]) / 2 if ok else NAN,
        depth5=(r["bd5"] + r["ad5"]) / 2 if r["d5_s"] >= MIN_VALID_S else NAN,
        imb1=r["imb1"] if ok else NAN,
        vol=r["vol"], n_trd=r["n_trd"], n_upd=r["n_upd"],
        rvol_bps=math.sqrt(r["rv1s"]) * 1e4 if r["n_rv"] >= 150 else NAN,
        es_bps=r["es_bps"] if r["q_es"] > 0 else NAN,
        rs60_bps=r["rs60_bps"] if r["q_h60"] > 0 else NAN,
        pi60_bps=r["pi60_bps"] if r["q_h60"] > 0 else NAN,
    )
    return v


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    cfg_path, bkt_path, out = sys.argv[1:]
    os.makedirs(out, exist_ok=True)
    cfg = load_config(cfg_path)
    num_cols = None

    # pass 1: volume per (sid, session date)
    vol = defaultdict(float)
    with open(bkt_path) as f:
        rd = csv.reader(f, delimiter="\t")
        hdr = next(rd)
        ix = {k: i for i, k in enumerate(hdr)}
        for row in rd:
            sid = int(row[ix["sid"]])
            if sid in cfg:
                vol[(sid, session_date(int(row[ix["t"]])))] += float(row[ix["vol"]])

    front = {}                                        # (product, sd) -> (sid, vol)
    for (sid, sd), v in vol.items():
        if sd.weekday() >= 5:
            continue
        key = (cfg[sid]["product"], sd)
        if key not in front or v > front[key][1]:
            front[key] = (sid, v)
    med = {}
    for p in {k[0] for k in front}:
        med[p] = statistics.median(v for (q, _), (_, v) in front.items() if q == p)
    thin = {k for k, (_, v) in front.items() if v < 0.2 * med[k[0]]}
    with open(os.path.join(out, "front.tsv"), "w") as f:
        f.write("product\tsession_date\tsid\tcontract\tvolume\tthin\n")
        for (p, sd), (sid, v) in sorted(front.items()):
            f.write(f"{p}\t{sd}\t{sid}\t{cfg[sid]['contract']}\t{v:.0f}\t{int((p, sd) in thin)}\n")

    # pass 2: front-month buckets
    rows = defaultdict(dict)                          # (product, sd) -> {seconds-of-day: row}
    num_cols = [c for c in hdr if c not in ("t", "sid")]
    with open(bkt_path) as f:
        rd = csv.reader(f, delimiter="\t")
        next(rd)
        for row in rd:
            sid, t = int(row[ix["sid"]]), int(row[ix["t"]])
            if sid not in cfg:
                continue
            sd = session_date(t)
            key = (cfg[sid]["product"], sd)
            if key not in front or front[key][0] != sid or key in thin:
                continue
            r = {c: fnum(row[ix[c]]) for c in num_cols}
            r["t"], r["sid"] = t, sid
            rows[key][t] = r

    products = sorted({k[0] for k in rows})
    tick = {p: cfg[front[(p, sd)][0]]["tick"] for (p, sd) in rows}

    # daily panel
    with open(os.path.join(out, "daily.tsv"), "w") as f:
        f.write("product\tsession_date\tsid\tvolume\ttrades\tvalid_h\trspread_bps\tspread_ticks\tdepth1\trvol_daily_bps\n")
        for (p, sd) in sorted(rows):
            rs = rows[(p, sd)].values()
            vs = sum(r["valid_s"] for r in rs)
            w = [(r["valid_s"], r) for r in rs if r["valid_s"] > 0 and not math.isnan(r["rspread_bps"])]
            ws = sum(x for x, _ in w)
            rsp = sum(x * r["rspread_bps"] for x, r in w) / ws if ws else NAN
            stk = sum(x * r["spread"] for x, r in w) / ws / tick[p] if ws else NAN
            d1 = sum(x * (r["bq1"] + r["aq1"]) / 2 for x, r in w) / ws if ws else NAN
            rv = math.sqrt(sum(r["rv1s"] for r in rs)) * 1e4
            f.write(f"{p}\t{sd}\t{front[(p, sd)][0]}\t{sum(r['vol'] for r in rs):.0f}\t{sum(r['n_trd'] for r in rs):.0f}"
                    f"\t{vs / 3600:.2f}\t{rsp:.4f}\t{stk:.4f}\t{d1:.2f}\t{rv:.2f}\n")

    # liquidity clock: per product, period, UTC time of day
    clock = defaultdict(lambda: defaultdict(list))    # (p, period, tod) -> metric -> [day values]
    for (p, sd), bk in rows.items():
        pers = periods_of(sd)
        for t, r in bk.items():
            tod = t % 86400 // 300
            vals = bucket_values(r, tick[p])
            for per in pers:
                d = clock[(p, per, tod)]
                for m in METRICS:
                    d[m].append(vals[m])
    with open(os.path.join(out, "clock.tsv"), "w") as f:
        f.write("product\tperiod\ttod_utc\t" + "\t".join(f"{m}\t{m}_se\t{m}_n" for m in METRICS) + "\n")
        for p in products:
            for per in PERIODS:
                for tod in range(288):
                    d = clock.get((p, per, tod))
                    if not d:
                        continue
                    cells = []
                    for m in METRICS:
                        mu, se, n = mean_se(d[m])
                        cells.append(f"{mu:.6g}\t{se:.4g}\t{n}")
                    f.write(f"{p}\t{per}\t{tod // 12:02d}:{tod % 12 * 5:02d}\t" + "\t".join(cells) + "\n")

    # sessions per day
    sess = {}                                          # (p, sd, s) -> metrics
    for (p, sd), bk in rows.items():
        day_vol = sum(r["vol"] for r in bk.values()) or NAN
        base = dt.datetime(sd.year, sd.month, sd.day, tzinfo=dt.timezone.utc).timestamp()
        for s, (a, b) in session_windows(sd).items():
            rs = [r for t, r in bk.items() if base + a <= t < base + b]
            if not rs:
                continue
            w = [r for r in rs if r["valid_s"] >= MIN_VALID_S]
            ws = sum(r["valid_s"] for r in w)

            def tw(fn):
                return sum(r["valid_s"] * fn(r) for r in w) / ws if ws else NAN

            def vw(col, qcol):
                q = sum(r[qcol] for r in rs if r[qcol] > 0)
                return sum(r[col] * r[qcol] for r in rs if r[qcol] > 0) / q if q else NAN

            hours = (b - a) / 3600
            sess[(p, sd, s)] = dict(
                rspread_bps=tw(lambda r: r["rspread_bps"]),
                spread_ticks=tw(lambda r: r["spread"]) / tick[p],
                depth1=tw(lambda r: (r["bq1"] + r["aq1"]) / 2),
                vol_per_h=sum(r["vol"] for r in rs) / hours,
                vol_share=sum(r["vol"] for r in rs) / day_vol,
                rvol_bps_per_h=math.sqrt(sum(r["rv1s"] for r in rs) / hours) * 1e4,
                es_bps=vw("es_bps", "q_es"), rs60_bps=vw("rs60_bps", "q_h60"), pi60_bps=vw("pi60_bps", "q_h60"),
                valid_frac=sum(r["valid_s"] for r in rs) / (b - a),
            )
    smetrics = list(next(iter(sess.values())).keys()) if sess else []
    with open(os.path.join(out, "session_daily.tsv"), "w") as f:
        f.write("product\tsession_date\tsession\t" + "\t".join(smetrics) + "\n")
        for (p, sd, s), v in sorted(sess.items()):
            f.write(f"{p}\t{sd}\t{s}\t" + "\t".join(f"{v[m]:.6g}" for m in smetrics) + "\n")

    with open(os.path.join(out, "session_summary.tsv"), "w") as f:
        f.write("product\tperiod\tsession\tmetric\tmean\tse\tn_days\n")
        for p in products:
            for per in PERIODS:
                for s in SESSIONS:
                    days = [v for (q, sd, ss), v in sess.items() if q == p and ss == s and per in periods_of(sd)]
                    for m in smetrics:
                        mu, se, n = mean_se([d[m] for d in days])
                        if n:
                            f.write(f"{p}\t{per}\t{s}\t{m}\t{mu:.6g}\t{se:.4g}\t{n}\n")

    # paired session differences (same day), all periods; Benjamini-Hochberg within the table
    tests = []
    for p in products:
        for per in PERIODS:
            for s1, s2 in (("us", "asia"), ("europe", "asia"), ("us", "europe")):
                for m in ("rspread_bps", "spread_ticks", "depth1", "rvol_bps_per_h", "es_bps", "pi60_bps", "rs60_bps"):
                    diffs = []
                    for (q, sd, ss), v in sess.items():
                        if q == p and ss == s1 and per in periods_of(sd) and (p, sd, s2) in sess:
                            diffs.append(v[m] - sess[(p, sd, s2)][m])
                    mu, se, n = mean_se(diffs)
                    if n >= 3 and se > 0:
                        z = mu / se
                        tests.append([p, per, f"{s1}-{s2}", m, mu, se, n, z, 2 * (1 - NORM.cdf(abs(z)))])
    bh(tests, 8)
    with open(os.path.join(out, "session_tests.tsv"), "w") as f:
        f.write("product\tperiod\tcontrast\tmetric\tmean_diff\tse\tn_days\tz\tp_normal\tq_bh\n")
        for r in tests:
            f.write("\t".join(str(x) if not isinstance(x, float) else f"{x:.6g}" for x in r) + "\n")

    # DST natural experiment: liquidity in the hour that changes role when each city shifts
    windows = {"us_open_1330_1430": (13.5, 14.5), "pre_us_1230_1330": (12.5, 13.5),
               "ldn_open_0700_0800": (7.0, 8.0), "ldn_0800_0900": (8.0, 9.0)}
    dst = []
    for p in products:
        daily = defaultdict(dict)                      # window -> {sd: (vol share, rspread)}
        for (q, sd), bk in rows.items():
            if q != p:
                continue
            day_vol = sum(r["vol"] for r in bk.values())
            base = dt.datetime(sd.year, sd.month, sd.day, tzinfo=dt.timezone.utc).timestamp()
            for wn, (h0, h1) in windows.items():
                rs = [r for t, r in bk.items() if base + h0 * 3600 <= t < base + h1 * 3600]
                w = [r for r in rs if r["valid_s"] >= MIN_VALID_S]
                ws = sum(r["valid_s"] for r in w)
                daily[wn][sd] = (sum(r["vol"] for r in rs) / day_vol if day_vol else NAN,
                                 sum(r["valid_s"] * r["rspread_bps"] for r in w) / ws if ws else NAN)
        for wn in windows:
            for k, name in ((0, "vol_share"), (1, "rspread_bps")):
                by = {per: [v[k] for sd, v in daily[wn].items() if per in periods_of(sd)] for per in ("pre", "mismatch", "post")}
                st = {per: mean_se(xs) for per, xs in by.items()}
                for a, b in (("mismatch", "pre"), ("post", "mismatch")):
                    (ma, sa, na), (mb, sb, nb) = st[a], st[b]
                    se = math.sqrt(sa ** 2 + sb ** 2) if na > 1 and nb > 1 else NAN
                    z = (ma - mb) / se if se and se > 0 else NAN
                    dst.append([p, wn, name, f"{a}-{b}", st[b][0], ma, ma - mb, se, z,
                                2 * (1 - NORM.cdf(abs(z))) if not math.isnan(z) else NAN, nb, na])
    with open(os.path.join(out, "dst_tests.tsv"), "w") as f:
        f.write("product\twindow_utc\tmetric\tcontrast\tmean_before\tmean_after\tdiff\tse\tz\tp_normal\tn_before\tn_after\n")
        for r in dst:
            f.write("\t".join(str(x) if not isinstance(x, float) else f"{x:.6g}" for x in r) + "\n")

    write_summary(out, products, sess, dst, front, thin)
    print(f"clock.py: {len(products)} products, {len(rows)} product-days, {len(thin)} thin days excluded -> {out}")


def bh(rows, pcol):
    """Append Benjamini-Hochberg q-values (over all rows) for p-values in column pcol."""
    order = sorted(range(len(rows)), key=lambda i: rows[i][pcol])
    m, q, prev = len(rows), [0.0] * len(rows), 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        prev = min(prev, rows[i][pcol] * m / rank)
        q[i] = prev
    for i, r in enumerate(rows):
        r.append(q[i])


def write_summary(out, products, sess, dst, front, thin):
    lines = ["# Stage-2 summary (auto-generated by analysis/clock.py)", "",
             "Front-month, Monday-Friday session dates; thin days excluded: "
             + (", ".join(f"{p} {sd}" for p, sd in sorted(thin)) or "none"), "",
             "## Session means over all days (rspread bps / spread ticks / L1 depth / volume share / 1-h vol bps)", "",
             "| product | asia | europe | us |", "|---|---|---|---|"]
    for p in products:
        cells = []
        for s in SESSIONS:
            days = [v for (q, sd, ss), v in sess.items() if q == p and ss == s]
            f = lambda m: mean_se([d[m] for d in days])[0]
            cells.append(f"{f('rspread_bps'):.2f} / {f('spread_ticks'):.2f} / {f('depth1'):.0f} / "
                         f"{f('vol_share'):.0%} / {f('rvol_bps_per_h'):.1f}")
        lines.append(f"| {p} | " + " | ".join(cells) + " |")
    lines += ["", "## DST natural experiment: volume share of the hour, change between periods (z)", "",
              "US open moves 14:30 -> 13:30 UTC on 3/10; London open moves 08:00 -> 07:00 UTC on 3/31.", "",
              "| product | 13:30-14:30 mismatch-pre | 07:00-08:00 post-mismatch |", "|---|---|---|"]
    for p in products:
        def get(w, c):
            for r in dst:
                if r[0] == p and r[1] == w and r[2] == "vol_share" and r[3] == c:
                    return f"{r[6]:+.1%} (z={r[8]:.1f})"
            return "n/a"
        lines.append(f"| {p} | {get('us_open_1330_1430', 'mismatch-pre')} | {get('ldn_open_0700_0800', 'post-mismatch')} |")
    with open(os.path.join(out, "summary.md"), "w") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
