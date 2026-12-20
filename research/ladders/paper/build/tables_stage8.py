# Executed by make_tables.py (shares its namespace: S, f, macro, tag, write, table_env, lad_tex, desc, ...).
# Simulation table (sim/out/main_sj*.tsv) and the stage-8 tables (results/paper_stats.md) when those files exist.

# ---------------------------------------------------------------- simulation
SRC[0] = "sim/out/main_sj0.6.tsv, main_sj1.4.tsv (sim/midquote_bias.py)"
SIM_PRICES = [("f", "Fair value"), ("mid", "Mid"), ("mic0.05", "Micro $\\eta{=}0.05$"),
              ("mic0.1", "Micro $\\eta{=}0.1$"), ("mic0.2", "Micro $\\eta{=}0.2$")]
SIM_K = [1.0, 2.0, 2.5, 4.0, 5.0]


def sim_cells(path):
    """{(rS, k, price): (mean IS, se, reps)}, {(rS, k): mean S/B mid-change ratio}"""
    if not os.path.exists(path):
        return None, None
    g, cr = defaultdict(list), defaultdict(list)
    for r in S.read_tsv(path):
        g[(r["rS"], float(r["kS"]), r["price"])].append(float(r["isS"]))
        if r["price"] == "f":
            cr[(r["rS"], float(r["kS"]))].append(float(r["chg_ratio"]))
    out = {k: (statistics.fmean(v), statistics.stdev(v) / math.sqrt(len(v)) if len(v) > 1 else float("nan"), len(v))
           for k, v in g.items()}
    return out, {k: statistics.fmean(v) for k, v in cr.items()}


SIM = {}
for sj in ("0.6", "1.4"):
    SIM[sj] = sim_cells(os.path.join(S.SIM, f"main_sj{sj}.tsv"))

if SIM["0.6"][0]:
    rows = []
    for sj, title in (("0.6", "Panel A. Jump s.d. 0.6 B ticks"), ("1.4", "Panel B. Jump s.d. 1.4 B ticks")):
        cells, ratio = SIM[sj]
        if not cells:
            continue
        rows.append(f"\\multicolumn{{13}}{{l}}{{\\emph{{{title}}}}} \\\\")
        for k in SIM_K:
            row = [f"{k:g}"]
            for rS in ("0.2", "0.1"):
                row.append(f"{ratio[(rS, k)]:.2f}")
                row += [f"{cells[(rS, k, p)][0]:.3f}" for p, _ in SIM_PRICES]
            rows.append(" & ".join(row) + " \\\\")
    reps6 = SIM["0.6"][0][("0.2", 1.0, "f")][2]
    reps14 = SIM["1.4"][0][("0.2", 1.0, "f")][2] if SIM["1.4"][0] else 0
    se_max = max(v[1] for c in (SIM["0.6"][0], SIM["1.4"][0] or {}) for v in c.values())
    write("t5_sim.tex", table_env(
        "tab:sim", "Monte Carlo: information share of a contract that differs from B only in its tick",
        "r" + "r" * 6 + "|" + "r" * 6,
        ["& \\multicolumn{6}{c|}{Equal information ($r_S=r_B=0.2$)} & "
         "\\multicolumn{6}{c}{S refreshes half as often ($r_S=0.1$)} \\\\",
         "& Mid chg. & Fair & & \\multicolumn{3}{c|}{Microprice} & Mid chg. & Fair & & "
         "\\multicolumn{3}{c}{Microprice} \\\\",
         "$k$ & S/B & value & Mid & $\\eta{=}0.05$ & $\\eta{=}0.1$ & $\\eta{=}0.2$ & S/B & value & Mid & "
         "$\\eta{=}0.05$ & $\\eta{=}0.1$ & $\\eta{=}0.2$ \\\\"],
        rows,
        "Simulated information share of S (midpoint of the Hasbrouck bounds) from the same VECM (20 lags, 1 ms grid) "
        "and code as in the data. The efficient price jumps with probability 0.02 per millisecond; each contract "
        "refreshes its fair value $f$ (the last efficient price it has seen) with probability $r$ per millisecond and "
        "quotes a one-tick spread on its own grid of $k$ B ticks. Mid: midpoint of that quote. Micro: "
        "$b+k\\cdot\\min\\{1,\\max\\{0,(f-b)/k+\\eta e\\}\\}$ with $e\\sim N(0,1)$ redrawn when $f$ changes, a microprice "
        "whose imbalance signal is noisy in proportion to the spread. Fair value: IS computed from $f$ itself (the "
        "benchmark: 0.5 under equal information). Mid chg. S/B: ratio of the numbers of mid changes of S and B. "
        f"Means over {reps6} (panel A) and {reps14} (panel B) replications of 1.5 million milliseconds; the largest "
        f"standard error of a mean is {se_max:.3f}.", "\\scriptsize", "3.5pt"))
    c6, r6 = SIM["0.6"]
    for k in SIM_K:
        kt = tag(f"{k:g}")
        for rS, ri in (("0.2", "Eq"), ("0.1", "Uneq")):
            for p, pn in (("f", "F"), ("mid", "Mid"), ("mic0.05", "MicA"), ("mic0.1", "MicB"), ("mic0.2", "MicC")):
                macro(f"Sim{pn}{ri}K{kt}", f"{c6[(rS, k, p)][0]:.2f}")
            macro(f"SimRatio{ri}K{kt}", f"{r6[(rS, k)]:.2f}")
    c14, r14 = SIM["1.4"]
    if c14:
        for k in SIM_K:
            kt = tag(f"{k:g}")
            macro(f"SimMidEqKLarge{kt}", f"{c14[('0.2', k, 'mid')][0]:.2f}")
            macro(f"SimMicBEqKLarge{kt}", f"{c14[('0.2', k, 'mic0.1')][0]:.2f}")
            macro(f"SimRatioEqKLarge{kt}", f"{r14[('0.2', k)]:.2f}")
    macro("SimReps", str(reps6))
    # mechanical gap (equal information, mid): IS at k = 1 minus IS at k
    for k in (2.5, 4.0, 5.0):
        macro(f"SimGapK{tag(f'{k:g}')}", f"{c6[('0.2', 1.0, 'mid')][0] - c6[('0.2', k, 'mid')][0]:.2f}")

# observed S/B mid-change ratios of the coarse-tick contracts (Table 1)
SRC[0] = "stage7_full_summary.md §1 (ratio of mid chg/h)"
for lad in S.COARSE_TICK:
    d = desc[lad]
    macro(f"ChgRatio{tag(lad)}", f"{S.num(d['mid chg/h S']) / S.num(d['mid chg/h B']):.2f}")

# ---------------------------------------------------------------- stage 8 (paper_stats.md)
PS_PATH = os.path.join(S.RESULTS, "paper_stats.md")


def raw_tables(path):
    """{section heading: [(head, [row cells, ...]), ...]} keeping duplicate column names (by position)"""
    out, sec, cur = defaultdict(list), "", None
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if line.startswith("#"):
            sec, cur = line.lstrip("#").strip(), None
        elif line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if cur is None:
                cur = (cells, [])
                out[sec].append(cur)
            elif not set("".join(cells)) <= set("-: "):
                cur[1].append(cells)
        else:
            cur = None
    return out


def sec_rows(tabs, prefix):
    for k, v in tabs.items():
        if k.startswith(prefix):
            return v[0]
    return None


def mm(x):
    """markdown number cell -> LaTeX (unicode minus, sign kept)"""
    if x is None or x in ("", "–"):
        return "--"
    return x.replace("−", "-").replace("-", "$-$")


def sig(t):
    """significance stars from a t-statistic string"""
    v = S.num(t)
    if v is None:
        return ""
    a = abs(v)
    return "^{***}" if a >= 2.576 else "^{**}" if a >= 1.96 else "^{*}" if a >= 1.645 else ""


HAVE8 = os.path.exists(PS_PATH)
if HAVE8:
    T8 = raw_tables(PS_PATH)
    SRC[0] = "results/paper_stats.md (stage 8, analysis/paperstats.py)"

    # ---- section 2: paired differences
    h2, r2 = sec_rows(T8, "2. Within")
    P2 = {}
    for c in r2:
        d = dict(zip(h2, c))
        P2[(d["variant"], d["price"], d["grid"], d["finer − coarser"])] = d
    # front-month-only rerun (session dates from 2025-03-03; paperstats --from-date), variant "front"
    PSM_PATH = os.path.join(S.RESULTS, "paper_stats_mar.md")
    TM = raw_tables(PSM_PATH) if os.path.exists(PSM_PATH) else None
    if TM:
        hm, rm = sec_rows(TM, "2. Within")
        for c in rm:
            d = dict(zip(hm, c))
            d["variant"] = "front"
            P2[("front", d["price"], d["grid"], d["finer − coarser"])] = d

    def pair_key(fine, coarse):
        return f"{fine} − {coarse}"

    rows = []
    for und, fine, coarse in S.PAIRS:
        k = pair_key(fine, coarse)
        cells = [und, f"{fine} $-$ {coarse}", f"{S.num(desc[f'{und}-{fine}']['tick S/B']):g} / "
                 f"{S.num(desc[f'{und}-{coarse}']['tick S/B']):g}"]
        for price in ("mid", "microprice"):
            d = P2.get(("all", price, "1 ms", k))
            if not d:
                cells += ["--"] * 4
                continue
            lo, hi = S.interval(d["95% block-bootstrap"])
            cells += [mm(d["mean"]), f"({mm(d['t NW'])})", f"[{f(lo, 3)}, {f(hi, 3)}]", d["share of days > 0"]]
        d = P2.get(("all", "mid", "1 ms", k))
        cells.append(d["days"] if d else "--")
        rows.append(" & ".join(cells) + " \\\\")
        for price, pn in (("mid", "mid"), ("microprice", "mic")):
            d = P2.get(("all", price, "1 ms", k))
            if d:
                t = tag(fine + coarse)
                macro(f"D{pn}{t}", mm(d["mean"]))
                macro(f"DT{pn}{t}", d["t NW"].replace("-", "$-$"))
                lo, hi = S.interval(d["95% block-bootstrap"])
                macro(f"DLo{pn}{t}", f(lo, 3))
                macro(f"DHi{pn}{t}", f(hi, 3))
                macro(f"DPos{pn}{t}", d["share of days > 0"])
                for v in ("rth", "eth", "l40", "front"):
                    dv = P2.get((v, price, "1 ms", k))
                    if dv:
                        macro(f"D{pn}{t}{v}", mm(dv["mean"]))
                        macro(f"DT{pn}{t}{v}", dv["t NW"].replace("-", "$-$"))
    write("t3_paired.tex", table_env(
        "tab:paired", "Same underlying, same large contract: finer-tick S minus coarser-tick S",
        "lllrrcr|rrcr|r",
        ["& & $k$ & \\multicolumn{4}{c|}{Midquote} & \\multicolumn{4}{c|}{Microprice} & \\\\",
         "Underlying & Finer $-$ coarser & fine / coarse & Mean & ($t$ NW) & 95\\% CI & Days $>0$ & "
         "Mean & ($t$ NW) & 95\\% CI & Days $>0$ & Days \\\\"],
        rows,
        "For each session date, the 1 ms information share of the finer-tick S (against B) minus that of the "
        "coarser-tick S (against the same B); both are estimated on the same day and the same B quotes. Mean over "
        "days; $t$ NW: Newey--West $t$-statistic (Bartlett kernel, 5 lags); 95\\% CI: moving-block bootstrap "
        "(blocks of 5 days, 9,999 draws); Days $>0$: share of days with a positive difference. $k$: tick of S in "
        "B ticks.", "\\scriptsize", "2.5pt"))

    # ---- section 3: regressions
    h3, r3 = sec_rows(T8, "3. Ladder-day")
    REG = {}
    for c in r3:
        REG[(c[0], c[1], c[2], c[3], c[4])] = c
    if TM:
        for c in sec_rows(TM, "3. Ladder-day")[1]:
            REG[("front", c[1], c[2], c[3], c[4])] = ["front"] + c[1:]

    def reg_cells(c):
        """[(coef, t cl, t DK) for share, tick, spread], N, days, ladders, R2"""
        trip = [(c[5 + 3 * i], c[6 + 3 * i], c[7 + 3 * i]) for i in range(3)]
        return trip, c[14], c[15], c[16], c[17]

    specs = [("pooled", "Pooled"), ("FE", "Underlying FE"), ("FE+spread", "FE + spread")]
    cols = [(p, s) for p in ("mid", "microprice") for s, _ in specs]
    lines = []
    for i, name in enumerate(["$\\log$ notional share of S", "$\\log$ tick ratio $k$", "$\\log$ spread ratio S/B"]):
        coef, tcl, tdk = [], [], []
        for p, s in cols:
            c = REG.get(("all", p, "1 ms", "isS", s))
            if c is None:
                coef.append("--"), tcl.append(""), tdk.append("")
                continue
            trip = reg_cells(c)[0][i]
            if trip[0] == "":
                coef.append(""), tcl.append(""), tdk.append("")
            else:
                coef.append(f"${S.num(trip[0]):.3f}{sig(trip[2])}$")
                tcl.append(f"({mm(trip[1])})")
                tdk.append(f"[{mm(trip[2])}]")
        lines.append(" & ".join([name] + coef) + " \\\\")
        lines.append(" & ".join([""] + tcl) + " \\\\")
        lines.append(" & ".join([""] + tdk) + " \\\\[2pt]")
    tail = []
    for lab, j in (("Ladder-days", 1), ("Session dates", 2), ("Ladders", 3), ("$R^2$", 4)):
        cells = [lab]
        for p, s in cols:
            c = REG.get(("all", p, "1 ms", "isS", s))
            cells.append(reg_cells(c)[j] if c else "--")
        tail.append(" & ".join(cells) + " \\\\")
    write("t4_regressions.tex", table_env(
        "tab:reg", "What explains the small contract's information share? Ladder-day regressions",
        "l" + "r" * 6,
        ["& \\multicolumn{3}{c}{Midquote} & \\multicolumn{3}{c}{Microprice} \\\\",
         "\\cmidrule(lr){2-4}\\cmidrule(lr){5-7}",
         "& " + " & ".join(n for _, n in specs) + " & " + " & ".join(n for _, n in specs) + " \\\\"],
        lines + ["\\midrule"] + tail,
        "Dependent variable: 1 ms information share of S (midpoint of the Hasbrouck bounds) of a ladder on a session "
        "date. Constant and underlying dummies not shown. FE: one dummy per underlying, so the tick coefficient is "
        "identified from GC, SI, HG, CL and NG, where a same-tick and a coarser-tick small contract trade against the "
        "same B. Spread ratio: time-weighted spread of S over that of B, both in B ticks (an outcome of the tick, "
        "shown as a decomposition). $t$-statistics in parentheses are clustered by session date, in brackets "
        "Driscoll--Kraay (5 lags); stars refer to the Driscoll--Kraay $t$: * 10\\%, ** 5\\%, *** 1\\%.",
        "\\scriptsize"))
    for p, pn in (("mid", "Mid"), ("microprice", "Mic")):
        for s, sn in (("pooled", "Pooled"), ("FE", "FE"), ("FE+spread", "Sp")):
            for v in ("all", "rth", "eth", "l40", "front"):
                for g in ("1 ms", "10 ms"):
                    c = REG.get((v, p, g, "isS", s))
                    if not c:
                        continue
                    trip = reg_cells(c)[0]
                    suf = ("" if v == "all" else v) + ("" if g == "1 ms" else "Ten")
                    for i, nm in enumerate(("Share", "Tick", "Spread")):
                        if trip[i][0]:
                            macro(f"B{nm}{pn}{sn}{suf}", f(S.num(trip[i][0]), 3))
                            macro(f"B{nm}{pn}{sn}{suf}T", f(S.num(trip[i][1]), 1))
                            macro(f"B{nm}{pn}{sn}{suf}DK", f(S.num(trip[i][2]), 1))

    # ---- robustness table: variants x prices, FE coefficients with DK t; stacked micro-mid; leave-one-out
    h4, r4 = sec_rows(T8, "4. Does the tick")
    D4 = {(c[0], c[1]): dict(zip(h4, c)) for c in r4}
    if TM:
        h4m, r4m = sec_rows(TM, "4. Does the tick")
        for c in r4m:
            D4[("front", c[1])] = dict(zip(h4m, ["front"] + c[1:]))
    rows = []
    VARS = [("all", "1 ms", "Whole day, 20 lags (baseline)"), ("all", "10 ms", "Whole day, 10 ms grid"),
            ("rth", "1 ms", "Regular hours 08:30--15:00 CT"), ("eth", "1 ms", "Outside regular hours"),
            ("l40", "1 ms", "Whole day, 40 lags"), ("front", "1 ms", "Front month only, from March 3")]
    for v, g, name in VARS:
        cells, tcells = [name], [""]
        for p in ("mid", "microprice"):
            for s, i in (("FE", 0), ("FE", 1), ("FE+spread", 1), ("FE+spread", 2)):
                c = REG.get((v, p, g, "isS", s))
                if not c:
                    cells.append("--")
                    tcells.append("")
                    continue
                trip = reg_cells(c)[0][i]
                cells.append(f"{f(S.num(trip[0]), 3)}")
                tcells.append(f"[{f(S.num(trip[2]), 1)}]")
        d = D4.get((v, g))
        if d:
            dd = d["Δ log tick ratio (micro − mid)"]
            cells.append(f"{f(S.num(dd), 3)}")
            tcells.append(f"({f(S.tstat(dd), 1)})")
        else:
            cells.append("--")
            tcells.append("")
        rows.append(" & ".join(cells) + " \\\\")
        rows.append(" & ".join(tcells) + " \\\\[1pt]")
        if d:
            suf = ("" if v == "all" else v) + ("" if g == "1 ms" else "Ten")
            macro(f"DTickMicMid{suf}", f(S.num(d["Δ log tick ratio (micro − mid)"]), 3))
            macro(f"DTickMicMid{suf}T", f(S.tstat(d["Δ log tick ratio (micro − mid)"]), 1))
    h5, r5 = sec_rows(T8, "5. Leave one")
    loo_rows = []
    for c in r5:
        d = dict(zip(h5, c))
        loo_rows.append(d)
    LOO = {(d["dropped"], d["price"]): d for d in loo_rows}
    rows.append("\\midrule")
    rows.append("\\multicolumn{10}{l}{\\emph{Leave one underlying out (whole day, 1 ms; $t$ clustered by date)}} \\\\")
    for drop in ("GC", "SI", "HG", "CL", "NG"):
        cells, tcells = [f"Without {drop}"], [""]
        for p in ("mid", "microprice"):
            d = LOO.get((drop, p))
            if not d:
                cells += ["--"] * 4
                tcells += [""] * 4
                continue
            sh, tk, tks = d["log share"], d["log tick ratio"], d["log tick ratio (FE+spread)"]
            for x in (sh, tk, tks):
                if S.num(x) is None:
                    cells.append("--")
                    tcells.append("")
                else:
                    cells.append(f"{f(S.num(x), 3)}")
                    tcells.append(f"({f(S.tstat(x), 1)})")
            cells.append("")
            tcells.append("")
        cells.append("")
        tcells.append("")
        rows.append(" & ".join(cells) + " \\\\")
        rows.append(" & ".join(tcells) + " \\\\[1pt]")
    for p, pn in (("mid", "Mid"), ("microprice", "Mic")):
        tk = [S.num(LOO[(dr, p)]["log tick ratio"]) for dr in ("GC", "SI", "HG", "CL", "NG") if (dr, p) in LOO]
        tks = [S.num(LOO[(dr, p)]["log tick ratio (FE+spread)"]) for dr in ("GC", "SI", "HG", "CL", "NG")
               if (dr, p) in LOO and S.num(LOO[(dr, p)]["log tick ratio (FE+spread)"]) is not None]
        if tk:
            macro(f"LooTick{pn}Min", f(min(tk), 3))
            macro(f"LooTick{pn}Max", f(max(tk), 3))
        if tks:
            macro(f"LooTickSp{pn}Min", f(min(tks), 3))
            macro(f"LooTickSp{pn}Max", f(max(tks), 3))
        # per dropped underlying: coefficient and date-clustered t (FE and FE+spread)
        for dr in ("GC", "SI", "HG", "CL", "NG"):
            d = LOO.get((dr, p))
            if not d:
                continue
            for col, kn in (("log tick ratio", "Tick"), ("log tick ratio (FE+spread)", "TickSp")):
                if S.num(d[col]) is not None:
                    macro(f"Loo{kn}{pn}No{dr}", f(S.num(d[col]), 3))
                    macro(f"Loo{kn}{pn}No{dr}T", f(S.tstat(d[col]), 1))
    if TM:
        h5m, r5m = sec_rows(TM, "5. Leave one")
        LOOM = {(d["dropped"], d["price"]): d for d in (dict(zip(h5m, c)) for c in r5m)}
        for dr in ("GC", "SI", "HG", "CL", "NG"):
            for p, pn in (("mid", "Mid"), ("microprice", "Mic")):
                d = LOOM.get((dr, p))
                if d and S.num(d["log tick ratio (FE+spread)"]) is not None:
                    macro(f"LooTickSp{pn}No{dr}front", f(S.num(d["log tick ratio (FE+spread)"]), 3))
                    macro(f"LooTickSp{pn}No{dr}frontT", f(S.tstat(d["log tick ratio (FE+spread)"]), 1))
    # smallest |t| of the tick coefficient across dropped underlyings, for the specifications that stay significant
    for p, pn, col, kn in (("mid", "Mid", "log tick ratio", "Tick"), ("mid", "Mid", "log tick ratio (FE+spread)", "TickSp"),
                           ("microprice", "Mic", "log tick ratio", "Tick")):
        ts = [abs(S.tstat(LOO[(dr, p)][col])) for dr in ("GC", "SI", "HG", "CL", "NG") if (dr, p) in LOO]
        if ts:
            macro(f"Loo{kn}{pn}MinAbsT", f(min(ts), 1))
    write("t7_robust.tex", table_env(
        "tab:robust", "Robustness of the ladder-day regressions",
        "l" + "r" * 9,
        ["& \\multicolumn{4}{c}{Midquote} & \\multicolumn{4}{c}{Microprice} & \\\\",
         "\\cmidrule(lr){2-5}\\cmidrule(lr){6-9}",
         "& \\multicolumn{2}{c}{FE} & \\multicolumn{2}{c}{FE + spread} & \\multicolumn{2}{c}{FE} & "
         "\\multicolumn{2}{c}{FE + spread} & Tick coef. \\\\",
         "Sample / specification & Share & Tick & Tick & Spread & Share & Tick & Tick & Spread & micro $-$ mid \\\\"],
        rows,
        "Coefficients of the underlying-FE regressions of Table~\\ref{tab:reg} (dependent variable: information share "
        "of S); Driscoll--Kraay $t$-statistics (5 lags) in brackets below each coefficient. Regular hours: the VECM uses only 1 ms grid "
        "points between 08:30 and 15:00 Chicago time (lags may reach before 08:30); outside regular hours: the "
        "complement of the same day, obtained by subtracting the regular-hours sufficient statistics from the "
        "whole-day ones. Front month only: session dates from March 3, 2025, after every expiry missing from the "
        "data (February Bitcoin and Ether; March crude oil, natural gas and copper) had expired or been rolled "
        "over. Last column: difference of the tick coefficient between the microprice and the midquote in a "
        "stacked FE regression ($t$ clustered by date in parentheses). Lower panel: FE regression without the named "
        "underlying (the tick coefficient is then identified from the other four).", "\\scriptsize", "2.5pt"))

    # ---- section 6: bound width
    h6, r6 = sec_rows(T8, "6. Width")
    for c in r6:
        d = dict(zip(h6, c))
        pn = "Mid" if d["price"] == "mid" else "Mic"
        v = "" if d["variant"] == "all" else d["variant"]
        macro(f"Width{pn}{v}", d["mean width hi − lo"])

    # ---- section 1: ladder means by variant (appendix table)
    h1, r1 = sec_rows(T8, "1. Mean")
    M1 = {c[0]: dict(zip(h1, c)) for c in r1}

    def a3row(lad):
        d = M1.get(lad, {})
        cells = [lad_tex(lad)]
        for v in ("all", "rth", "eth", "l40"):
            for p in ("mid", "microprice"):
                cells.append(d.get(f"IS {p} {v}", "--").replace("–", "--"))
        cells.append(d.get("days rth", "--"))
        return cells

    a3row.ncol = 10
    write("ta3_variants.tex", table_env(
        "tab:variants", "Mean 1 ms information share of S by trading period and lag length",
        "l" + "rr" * 4 + "r",
        ["& \\multicolumn{2}{c}{Whole day} & \\multicolumn{2}{c}{Regular hours} & \\multicolumn{2}{c}{Outside RTH} "
         "& \\multicolumn{2}{c}{40 lags} & Days \\\\",
         "\\cmidrule(lr){2-3}\\cmidrule(lr){4-5}\\cmidrule(lr){6-7}\\cmidrule(lr){8-9}",
         "Ladder" + " & Mid & Micro" * 4 + " & RTH \\\\"],
        group_rows(a3row, GROUPS),
        "Means over session dates of the midpoint of the Hasbrouck bounds, 1 ms grid. Regular hours: 08:30--15:00 "
        "Chicago time; outside: the rest of the session (whole day minus regular hours, from the sufficient "
        "statistics). 40 lags: whole day with 40 instead of 20 lags (40 ms).", "\\scriptsize"))
    for lad in S.LADDERS:
        d = M1.get(lad)
        if d:
            for v in ("rth", "eth", "l40"):
                macro(f"IS{tag(lad)}{v}", d.get(f"IS mid {v}", "--"))
                macro(f"ISm{tag(lad)}{v}", d.get(f"IS microprice {v}", "--"))

# ---------------------------------------------------------------- descriptive macros (Table 1) and derived numbers
SRC[0] = "stage7_full_summary.md §1-§2 (derived: share coefficient x ln 10 from paper_stats.md §3)"
for lad in S.LADDERS:
    d = desc[lad]
    t = tag(lad)
    macro(f"VolB{t}", d["vol B/day"])
    macro(f"VolS{t}", d["vol S/day"])
    macro(f"K{t}", d["tick S/B"])
    macro(f"Q{t}", d["ratio"])
    macro(f"SpS{t}", d["spread S (B ticks)"])
    macro(f"SpB{t}", d["spread B (ticks)"])
    macro(f"MidChgB{t}", d["mid chg/h B"])
    macro(f"MidChgS{t}", d["mid chg/h S"])
    macro(f"VolRatio{t}", f"{S.num(d['vol S/day']) / S.num(d['vol B/day']):.1f}")
# effect of a tenfold increase of the notional share (log coefficient x ln 10), from the regression macros
for key in ("BShareMidFE", "BShareMicFE", "BShareMidPooled", "BShareMicPooled"):
    v = MACROS.get(tag(key))
    if v is not None:
        macro(key + "Tenfold", f"{float(v.replace('$-$', '-')) * math.log(10):.2f}")
# Hasbrouck bounds: ladder with the widest and the narrowest mean width (stage 7, 1 ms midquote)
widths = {lad: S.num(v7[lad]["1 ms"]["IS(S) hi"]) - S.num(v7[lad]["1 ms"]["IS(S) lo"]) for lad in S.LADDERS}
macro("WidthMaxLadder", lad_tex(max(widths, key=widths.get)))
macro("WidthMax", f"{max(widths.values()):.2f}")
macro("WidthMinLadder", lad_tex(min(widths, key=widths.get)))
macro("WidthMin", f"{min(widths.values()):.2f}")
macro("NUnderlyings", str(len({lad.split("-")[0] for lad in S.LADDERS})))
macro("NSameTick", str(len(S.SAME_TICK)))
macro("NCoarseTick", str(len(S.COARSE_TICK)))
for lad in S.LADDERS:
    d = desc[lad]
    macro(f"SpOwn{tag(lad)}", d["spread S (own ticks)"])
    macro(f"DepthS{tag(lad)}", d["depth S (B eq)"])
    macro(f"DepthB{tag(lad)}", d["depth B"])


# widening of the within-underlying gap from midquote to microprice: data and the largest in the simulation
SRC[0] = "results/paper_stats.md §2 minus; sim/out/main_sj0.6.tsv"
def _num(s):
    return float(s.replace("$-$", "-").replace("+", ""))


for und, fine, coarse in S.PAIRS:
    t = tag(fine + coarse)
    if tag(f"Dmid{t}") in MACROS and tag(f"Dmic{t}") in MACROS:
        macro(f"Widen{t}", f(_num(MACROS[tag(f'Dmic{t}')]) - _num(MACROS[tag(f'Dmid{t}')]), 2, True))
if SIM["0.6"][0]:
    c6 = SIM["0.6"][0]
    for k in (2.5, 4.0, 5.0):
        best = -1.0
        for rf in ("0.2", "0.1"):
            for rc in ("0.2", "0.1"):
                gm = c6[(rf, 1.0, "mid")][0] - c6[(rc, k, "mid")][0]
                for eta in ("mic0.05", "mic0.1", "mic0.2"):
                    best = max(best, c6[(rf, 1.0, eta)][0] - c6[(rc, k, eta)][0] - gm)
        macro(f"SimMaxWidenK{tag(f'{k:g}')}", f(best, 2, True))


# Bitcoin ladder by contract month: the February contracts (BTCG5/MBTG5) are not in the instrument list, so until their expiry
# on 2025-02-28 the ladder uses the March contracts (then the second month); NQ-MNQ for comparison (same split)
SER_PATH = os.path.join(S.RESULTS, "series.tsv")
if os.path.exists(SER_PATH):
    SRC[0] = "results/series.tsv (stage 8), split at session date 2025-02-28 (expiry of the February Bitcoin contract)"
    ser = defaultdict(dict)
    for r in S.read_tsv(SER_PATH):
        if r["variant"] == "all" and r["grid"] == "1":
            ser[(r["ladder"], r["kind"])][r["sd"]] = float(r["isS"])
    for lad in ("BTC-MBT", "NQ-MNQ"):
        for kind, kn in (("V", ""), ("U", "m")):
            d = ser.get((lad, kind), {})
            pre = [v for sd, v in d.items() if sd < "2025-02-28"]
            post = [v for sd, v in d.items() if sd >= "2025-02-28"]
            if pre and post:
                macro(f"IS{kn}Pre{tag(lad)}", f(sum(pre) / len(pre), 3))
                macro(f"IS{kn}Post{tag(lad)}", f(sum(post) / len(post), 3))
                if lad == "BTC-MBT":
                    macro(f"NPre{kn}{tag(lad)}", str(len(pre)))
                    macro(f"NPost{kn}{tag(lad)}", str(len(post)))
                    macro(f"FracPostAboveHalf{kn}{tag(lad)}", f(sum(v > 0.5 for v in post) / len(post), 2))
                    macro(f"FracPreBelowHalf{kn}{tag(lad)}", f(sum(v < 0.5 for v in pre) / len(pre), 2))

# attribution of the front-month-only rerun
for _k in list(MSRC):
    if "front" in _k:
        MSRC[_k] = "results/paper_stats_mar.md (stage 8 paperstats --from-date 2025-03-03)"
for _v in ("all",):
    _c = REG.get(("front", "mid", "1 ms", "isS", "FE")) if HAVE8 else None
    if _c:
        SRC[0] = "results/paper_stats_mar.md (stage 8 paperstats --from-date 2025-03-03)"
        macro("NDaysFront", _c[15])
