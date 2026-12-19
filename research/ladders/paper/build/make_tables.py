#!/usr/bin/env python3
"""Generate the LaTeX tables of the paper from the result files (see sources.py). Run from paper/:
    python3 build/make_tables.py
Writes tables/*.tex and results/numbers.tex (\\newcommand macros for numbers quoted in the text).
"""
import math
import os
import statistics
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources as S  # noqa: E402

OUT = os.path.join(S.PAPER, "tables")
MACROS = {}
MSRC = {}
SRC = ["stage7_full_summary.md (pairrep report of stage 7)"]


def macro(name, value):
    MACROS[tag(name)] = value
    MSRC[tag(name)] = SRC[0]
    return value


def f(x, nd=3, sign=False):
    if x is None or (isinstance(x, float) and x != x):
        return "--"
    s = f"{x:+.{nd}f}" if sign else f"{x:.{nd}f}"
    return s.replace("-", "$-$") if s.startswith("-") or "-" in s else s


def fi(x):
    return "--" if x is None else f"{x:,.0f}"


DIGIT = dict(zip("0123456789", ["Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"]))


def tag(s):
    """macro-safe name: letters only"""
    return "".join(DIGIT.get(c, c) for c in s if c.isalnum())


def lad_tex(lad):
    b, s = lad.split("-", 1)
    return f"{b}--{s}"


def write(name, body):
    with open(os.path.join(OUT, name), "w", encoding="utf-8") as fo:
        fo.write(body)


def table_env(label, caption, colspec, head, rows, note, size="\\small", sep="4pt"):
    lines = ["\\begin{table}[!htbp]", "\\centering", size, f"\\setlength{{\\tabcolsep}}{{{sep}}}",
             f"\\caption{{{caption}}}", f"\\label{{{label}}}",
             f"\\begin{{tabular}}{{{colspec}}}", "\\toprule"]
    lines += head + ["\\midrule"] + rows + ["\\bottomrule", "\\end{tabular}"]
    if note:
        lines += ["\\par\\vspace{0.4em}", "\\begin{minipage}{\\linewidth}\\footnotesize", note, "\\end{minipage}"]
    lines += ["\\end{table}", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- stage 7
md7 = S.stage7()
desc = {r["ladder"]: r for r in S.section(md7, "1. Description")[0]}
v7 = defaultdict(dict)
for r in S.section(md7, "2. Price discovery")[0]:
    v7[r["ladder"]][r["grid"]] = r
for r in S.section(md7, "9. Robustness")[0]:
    v7[r["ladder"]][r["grid"]] = r
catch = {r["ladder"]: r for r in S.section(md7, "4. S aggressor")[0]}
resp = {(r["ladder"], r["leg"]): r for r in S.section(md7, "5. Mid changes")[0]}
cross = defaultdict(dict)
for r in S.section(md7, "6. Crossed")[0]:
    cross[r["ladder"]][r["dir"]] = r
impact = defaultdict(dict)
for r in S.section(md7, "3. Aggressor")[0]:
    impact[r["ladder"]][r["notional (B eq)"]] = r
orders = {(r["ladder"], r["leg"]): r for r in S.section(md7, "7. Order sizes")[0]}
xs7 = S.section(md7, "8. Cross-section")
xs7m = S.section(md7, "9. Robustness")


def group_rows(fn, ladders_by_group):
    rows = []
    for title, lads in ladders_by_group:
        rows.append(f"\\multicolumn{{{fn.ncol}}}{{l}}{{\\emph{{{title}}}}} \\\\")
        for lad in lads:
            rows.append(" & ".join(fn(lad)) + " \\\\")
    return rows


GROUPS = [("Panel A. Small contract with the same tick as B", S.SAME_TICK),
          ("Panel B. Small contract with a coarser tick than B", S.COARSE_TICK)]


# Table 1: ladders
def t1row(lad):
    d = desc[lad]
    return [lad_tex(lad), S.ASSET[lad.split("-")[0]], d["ratio"], d["tick S/B"], d["days"], d["vol B/day"],
            d["vol S/day"], d["S notional share"], d["spread B (ticks)"], d["spread S (own ticks)"],
            d["spread S (B ticks)"], d["mid chg/h B"], d["mid chg/h S"]]


t1row.ncol = 13
write("t1_ladders.tex", table_env(
    "tab:ladders", "Contract-size ladders: specifications and activity",
    "llrrrrrrrrrrr",
    ["Ladder & Asset & $q_B/q_S$ & $k$ & Days & \\multicolumn{2}{c}{Volume/day (contracts)} & Notional & "
     "\\multicolumn{3}{c}{Time-weighted spread} & \\multicolumn{2}{c}{Mid changes/h} \\\\",
     "\\cmidrule(lr){6-7}\\cmidrule(lr){9-11}\\cmidrule(lr){12-13}",
     "B--S & class & & & & B & S & share S & B & S (own) & S (B ticks) & B & S \\\\"],
    group_rows(t1row, GROUPS),
    "Each ladder pairs a large contract B with a smaller contract S on the same underlying and expiry. "
    "$q_B/q_S$: contract size of B in units of S. $k$: tick of S in ticks of B (relative tick ratio), from the CME "
    "instrument definitions. Days: session dates (22:00--22:00 UTC) used, one maturity per date (the one with the "
    "largest B volume). Notional share S: S volume in B-contract equivalents over the sum of both. Spreads are "
    "time-weighted averages of the quoted spread in ticks; S (B ticks) $=$ S (own) $\\times k$. Mid changes per hour "
    "of valid two-sided quotes. Sample: 60 session dates from February 3 to April 30, 2025.", "\\scriptsize"))

# Table 2: information shares at 1 ms


def t2row(lad):
    a, m = v7[lad]["1 ms"], v7[lad]["1 ms micro"]
    return [lad_tex(lad), a["IS(S) lo"], a["IS(S) hi"], a["IS(S) mid mean"], a["CS(S) median"], a["ILS(S) median"],
            m["IS(S) mid mean"], m["CS(S) median"], m["ILS(S) median"], desc[lad]["S notional share"]]


t2row.ncol = 10
write("t2_is.tex", table_env(
    "tab:is", "Price discovery share of the small contract at 1 ms",
    "lrrrrr|rrr|r",
    ["& \\multicolumn{5}{c|}{Midquote} & \\multicolumn{3}{c|}{Microprice} & Notional \\\\",
     "Ladder & IS low & IS high & IS & CS & ILS & IS & CS & ILS & share S \\\\"],
    group_rows(t2row, GROUPS),
    "Information share (IS) of S from a bivariate VECM with 20 lags on a 1 ms grid of TransactTime, estimated "
    "per session date. IS low/high: means of the two Cholesky-ordering bounds \\citep{hasbrouck1995}; IS: mean of "
    "their midpoint. CS: Gonzalo--Granger component share \\citep{gonzalo1995}; ILS: information leadership share "
    "\\citep{putnins2013}; medians over days. Microprice: $p=b+(a-b)\\,q^b/(q^b+q^a)$ with the sizes at the "
    "touch. Prices of both legs in ticks of B.", "\\scriptsize"))


# Table 6: mechanisms (within-underlying)
def resp1(lad, leg):
    r = resp.get((lad, leg))
    return S.num(r["pass-through 1ms"]) if r else None


def share_lt1(lad):
    xs = [S.num(r["share < 1 ms"]) for r in cross[lad].values()]
    eps = [S.num(r["episodes/day"]) for r in cross[lad].values()]
    return sum(x * e for x, e in zip(xs, eps)) / sum(eps)


def toward(lad):
    c = catch[lad]["toward B"]
    return float(c.split("(")[1].rstrip("%)")) / 100


def imp12(lad):
    r = impact[lad].get("1-2")
    return (S.num(r["S - B at 60s (paired)"]), S.tstat(r["S - B at 60s (paired)"])) if r else (None, None)


rows6 = []
for und, fine, coarse in [("GC", "MGC", "QO"), ("GC", "MGC", "1OZ"), ("SI", "SIL", "QI"), ("HG", "MHG", "QC"),
                          ("CL", "MCL", "QM"), ("NG", "MNG", "QG")]:
    lf, lc = f"{und}-{fine}", f"{und}-{coarse}"
    cells = [und, f"{fine} / {coarse}"]
    cells += [f"{toward(lf):.2f} / {toward(lc):.2f}", f"{resp1(lf, 'S'):.3f} / {resp1(lc, 'S'):.3f}",
              f"{resp1(lf, 'B'):.3f} / {resp1(lc, 'B'):.3f}", f"{share_lt1(lf):.2f} / {share_lt1(lc):.2f}"]
    a, b = imp12(lf), imp12(lc)
    cells += [f"{f(a[0], 2, True)} ({a[1]:.1f}) / {f(b[0], 2, True)} ({b[1]:.1f})" if a[0] is not None and b[0] is not None else "--"]
    rows6.append(" & ".join(cells) + " \\\\")
rows6.append("\\midrule")
for lad in ["ES-MES", "NQ-MNQ", "RTY-M2K", "YM-MYM", "BTC-MBT", "ETH-MET"]:
    a = imp12(lad)
    rows6.append(" & ".join([lad.split("-")[0], lad.split("-")[1], f"{toward(lad):.2f}", f"{resp1(lad, 'S'):.3f}",
                             f"{resp1(lad, 'B'):.3f}", f"{share_lt1(lad):.2f}",
                             f"{f(a[0], 2, True)} ({a[1]:.1f})" if a[0] is not None else "--"]) + " \\\\")
write("t6_mechanisms.tex", table_env(
    "tab:mech", "How the two kinds of small contract trade against the large one",
    "llccccc",
    ["& S (finer / coarser) & Catch-up share & Pass-through & Pass-through & Crosses cleared & "
     "B-move of S trade \\\\",
     "Underlying & & of S trades & S$\\to$B, 1 ms & B$\\to$S, 1 ms & within 1 ms & minus B trade, 60 s \\\\"],
    rows6,
    "Catch-up share: fraction of S aggressor trades that arrive when S's mid lags B's by at least half a B tick and "
    "move S toward B. Pass-through X$\\to$Y: sum of Y's signed mid moves within 1 ms of a mid change of X over the "
    "sum of X's absolute mid changes. Crosses cleared: share of episodes in which one leg's bid exceeds the other's "
    "ask (in common units) that end within 1 ms, weighted by episodes per day. Last column: B's mid move 60 s after "
    "an S aggressor trade of 1--2 B-contract equivalents minus that after a B trade of the same notional, in B ticks, "
    "paired by day (day-clustered $t$ in parentheses). Upper panel: underlyings with two small contracts (finer / "
    "coarser tick); lower panel: same-tick ladders.", "\\scriptsize"))

# Appendix: horizons


def a1row(lad):
    cells = [lad_tex(lad)]
    for g in ("1 ms", "10 ms", "100 ms", "1000 ms"):
        r = v7[lad][g]
        cells += [r["IS(S) mid mean"], f"{S.num(r['IS(S) hi']) - S.num(r['IS(S) lo']):.2f}", r["CS(S) median"]]
    return cells


a1row.ncol = 13
write("ta1_horizons.tex", table_env(
    "tab:horizons", "Information share of S by sampling frequency (midquote)",
    "l" + "rrr" * 4,
    ["& \\multicolumn{3}{c}{1 ms} & \\multicolumn{3}{c}{10 ms} & \\multicolumn{3}{c}{100 ms} & "
     "\\multicolumn{3}{c}{1 s} \\\\",
     "\\cmidrule(lr){2-4}\\cmidrule(lr){5-7}\\cmidrule(lr){8-10}\\cmidrule(lr){11-13}",
     "Ladder" + " & IS & width & CS" * 4 + " \\\\"],
    group_rows(a1row, GROUPS),
    "IS: mean over days of the midpoint of the Hasbrouck bounds; width: mean upper minus lower bound; CS: median "
    "component share. Same VECM (20 lags) on each grid. As the grid coarsens the bounds widen and the midpoint "
    "drifts to 0.5, which is why the paper uses the 1 ms grid \\citep{hasbrouck2021}.", "\\scriptsize"))

# Appendix: MBO order sizes
rows = []
for lad in S.LADDERS:
    b, s = orders.get((lad, "B")), orders.get((lad, "S"))
    if not s:
        continue
    rows.append(" & ".join([lad_tex(lad), b["new = 1 lot"], s["new = 1 lot"], s["new <= 2 B contracts"],
                            b["aggr = 1 lot"], s["aggr = 1 lot"], s["aggr <= 1 B contract"], s["mean aggr (B eq)"],
                            b["aggressors/day"], s["aggressors/day"]]) + " \\\\")
write("ta2_orders.tex", table_env(
    "tab:orders", "Order sizes from the market-by-order feed",
    "lrrrrrrrrr",
    ["& \\multicolumn{3}{c}{New orders} & \\multicolumn{4}{c}{Aggressor orders} & \\multicolumn{2}{c}{Aggressors/day} \\\\",
     "\\cmidrule(lr){2-4}\\cmidrule(lr){5-8}\\cmidrule(lr){9-10}",
     "Ladder & B: 1 lot & S: 1 lot & S: $\\le$2 B eq. & B: 1 lot & S: 1 lot & S: $\\le$1 B eq. & S mean (B eq.) & B & S \\\\"],
    rows,
    "Shares of new limit orders and of aggressor orders by size, from the MBO records (order entries and the "
    "order-level fills of each match event). B eq.: size in B-contract equivalents. Size bins are whole size "
    "classes, so `$\\le$1 B eq.' for a contract one tenth of B counts aggressors of 1 to 10 lots.", "\\scriptsize"))

# Regressions from stage 7 (date-clustered); replaced by stage-8 table when available


def reg7(tables, grid, dep, spec):
    for t in tables:
        for r in t:
            if r.get("grid") == grid and r.get("dependent") == dep and r.get("spec") == spec:
                return r
    return None


# ---------------------------------------------------------------- numbers quoted in the text (stage 7)
macro("NLadders", str(len(desc)))
macro("NLadderDays", reg7(xs7, "1 ms", "isS", "pooled")["N ladder-days"])
macro("NDays", reg7(xs7, "1 ms", "isS", "pooled")["days"])
for key, (grid, dep, spec, col) in {
    "BShareMidFE": ("1 ms", "isS", "underlying FE", "log S notional share"),
    "BTickMidFE": ("1 ms", "isS", "underlying FE", "log tick ratio (S/B)"),
    "BTickMidPooled": ("1 ms", "isS", "pooled", "log tick ratio (S/B)"),
    "BShareMidPooled": ("1 ms", "isS", "pooled", "log S notional share"),
    "BTickMidSp": ("1 ms", "isS", "underlying FE + spread", "log tick ratio (S/B)"),
    "BSpMidSp": ("1 ms", "isS", "underlying FE + spread", "log spread ratio (S/B)"),
}.items():
    r = reg7(xs7, grid, dep, spec)
    macro(key, f(S.num(r[col]), 3))
    macro(key + "T", f"{S.tstat(r[col]):.1f}")
for key, (grid, dep, spec, col) in {
    "BShareMicFE": ("1 ms micro", "isS", "underlying FE", "log S notional share"),
    "BTickMicFE": ("1 ms micro", "isS", "underlying FE", "log tick ratio (S/B)"),
    "BTickMicSp": ("1 ms micro", "isS", "underlying FE + spread", "log tick ratio (S/B)"),
    "BSpMicSp": ("1 ms micro", "isS", "underlying FE + spread", "log spread ratio (S/B)"),
}.items():
    r = reg7(xs7m, grid, dep, spec)
    macro(key, f(S.num(r[col]), 3))
    macro(key + "T", f"{S.tstat(r[col]):.1f}")
for lad in S.LADDERS:
    t = tag(lad)
    macro(f"IS{t}", v7[lad]["1 ms"]["IS(S) mid mean"])
    macro(f"ISm{t}", v7[lad]["1 ms micro"]["IS(S) mid mean"])
    macro(f"Sh{t}", desc[lad]["S notional share"])
    macro(f"ISfh{t}", v7[lad]["1 ms"]["IS(S) mid IS-period"])
    macro(f"ISsh{t}", v7[lad]["1 ms"]["IS(S) mid OOS"])
    macro(f"ISst{t}", v7[lad]["1 ms"]["IS(S) mid stress"])
    macro(f"CS{t}", v7[lad]["1 ms"]["CS(S) median"])
    macro(f"CSm{t}", v7[lad]["1 ms micro"]["CS(S) median"])
    macro(f"ISlo{t}", v7[lad]["1 ms"]["IS(S) lo"])
    macro(f"IShi{t}", v7[lad]["1 ms"]["IS(S) hi"])
    macro(f"ISmfh{t}", v7[lad]["1 ms micro"]["IS(S) mid IS-period"])
    macro(f"ISmsh{t}", v7[lad]["1 ms micro"]["IS(S) mid OOS"])
    macro(f"Tw{t}", f"{toward(lad) * 100:.0f}")
for leg in ("B", "S"):
    for lad in ("ES-MES", "NQ-MNQ", "BTC-MBT", "GC-MGC", "GC-QO", "GC-1OZ", "CL-MCL", "CL-QM", "NG-MNG", "NG-QG",
                "SI-SIL", "SI-QI", "HG-MHG", "HG-QC"):
        macro(f"PT{leg}{tag(lad)}", f"{resp1(lad, leg):.2f}")
for lad in ("ES-MES", "NQ-MNQ", "RTY-M2K", "YM-MYM", "GC-MGC", "GC-QO", "SI-SIL", "SI-QI", "CL-MCL", "CL-QM",
            "NG-MNG", "NG-QG", "HG-MHG", "HG-QC", "BTC-MBT"):
    a = imp12(lad)
    macro(f"Imp{tag(lad)}", f(a[0], 2, True))
    macro(f"Imp{tag(lad)}T", f"{a[1]:.1f}")
for lad in ("ES-MES", "NQ-MNQ", "YM-MYM"):
    r = impact[lad][">=25"]
    macro(f"ImpBig{tag(lad)}", f(S.num(r["S - B at 60s (paired)"]), 1, True))
    macro(f"ImpBig{tag(lad)}T", f"{S.tstat(r['S - B at 60s (paired)']):.1f}")
# paired (stage 7, iid t) as fallback
p7 = {}
for t, kind in ((xs7[1], "mid"), (xs7m[2], "mic")):
    for r in t:
        if r["grid"] in ("1 ms", "1 ms micro"):
            p7[(kind, r["finer-tick S"], r["coarser-tick S"])] = r
for und, fine, coarse in S.PAIRS:
    for kind in ("mid", "mic"):
        r = p7[(kind, fine, coarse)]
        macro(f"D{kind}{tag(fine + coarse)}", f(S.num(r["IS(S) finer - coarser"]), 3, True))

# ---------------------------------------------------------------- stage 8 and simulation
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tables_stage8.py")).read())

TABLE_SRC = {
    "t1_ladders.tex": "stage7_full_summary.md §1", "t2_is.tex": "stage7_full_summary.md §2, §9",
    "t6_mechanisms.tex": "stage7_full_summary.md §3-§6", "ta1_horizons.tex": "stage7_full_summary.md §2",
    "ta2_orders.tex": "stage7_full_summary.md §7", "t5_sim.tex": "sim/out/main_sj0.6.tsv, sim/out/main_sj1.4.tsv",
    "t3_paired.tex": "results/paper_stats.md §2", "t4_regressions.tex": "results/paper_stats.md §3",
    "t7_robust.tex": "results/paper_stats.md §3-§5", "ta3_variants.tex": "results/paper_stats.md §1"}
with open(os.path.join(S.RESULTS, "EVIDENCE_INDEX.md"), "w", encoding="utf-8") as fo:
    fo.write("# EVIDENCE_INDEX — contract-size ladders paper\n\n"
             "Generated by build/make_tables.py; do not edit. Every number in the text is a macro below "
             "(results/numbers.tex); every table cell comes from the source named in the table rows. Values are "
             "listed as typeset ($-$ is a minus sign).\n\n"
             "| # | Paper location | Value(s) | Source file | Generating script | Last verified |\n|---|---|---|---|---|---|\n")
    today = __import__("datetime").date.today().isoformat()
    i = 0
    for t in sorted(os.listdir(OUT)):
        i += 1
        fo.write(f"| {i} | tables/{t} (all cells) | see table | {TABLE_SRC.get(t, '?')} | build/make_tables.py | {today} |\n")
    for k in sorted(MACROS):
        i += 1
        v = MACROS[k].replace("$-$", "-").replace("|", "/")
        fo.write(f"| {i} | \\{k} | {v} | {MSRC[k]} | build/make_tables.py | {today} |\n")
with open(os.path.join(S.RESULTS, "numbers.tex"), "w", encoding="utf-8") as fo:
    fo.write("% generated by build/make_tables.py -- do not edit\n")
    for k, v in sorted(MACROS.items()):
        fo.write(f"\\newcommand{{\\{k}}}{{{v}}}\n")
print(f"make_tables: {len(os.listdir(OUT))} tables, {len(MACROS)} macros")
