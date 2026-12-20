#!/usr/bin/env python3
"""Write the research portal's F2 study data (research-portal/portal/data/yicheng_study.json) from the paper's results.
Run from paper/ after make_tables.py:
    python3 build/make_tables.py && python3 build/make_portal.py

The JSON keeps the layout the portal's F2 view reads (kpis, rankings, fine, pass, ...). Every number in it, including
those inside sentences, is copied from a file that make_tables.py or the VM runs wrote:
  tables/t1_ladders.tex      contract specifications and activity per ladder
  tables/t2_is.tex           IS bounds, IS, CS and ILS of the small contract (midquote and microprice)
  tables/ta3_variants.tex    IS of the small contract: whole day, 08:30-15:00 Chicago time, rest of the day
  tables/t6_mechanisms.tex   trade-based mechanisms (aggressor side from the Trade Summary messages)
  results/paper_stats.md     section 2: finer-tick minus coarser-tick share within an underlying
  results/series.tsv         daily 1 ms IS of the small contract for BTC-MBT and NQ-MNQ
  results/numbers.tex        headline numbers quoted in the text
Standard library only. The output is deterministic (no timestamps).
"""
import csv
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources as S  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(S.PAPER)))
OUT = os.path.join(REPO, "research-portal", "portal", "data", "yicheng_study.json")
TABLES = os.path.join(S.PAPER, "tables")

# Contract names for readers who do not know CME symbols (from CME product pages; sizes as in t1 q_B/q_S).
NAMES = {
    "ES": "E-mini S&P 500", "MES": "Micro E-mini S&P 500", "NQ": "E-mini Nasdaq-100", "MNQ": "Micro E-mini Nasdaq-100",
    "RTY": "E-mini Russell 2000", "M2K": "Micro E-mini Russell 2000", "YM": "E-mini Dow", "MYM": "Micro E-mini Dow",
    "GC": "Gold (100 oz)", "MGC": "Micro Gold (10 oz)", "QO": "E-mini Gold (50 oz)", "1OZ": "1-Ounce Gold",
    "SI": "Silver (5,000 oz)", "SIL": "Micro Silver (1,000 oz)", "QI": "E-mini Silver (2,500 oz)",
    "HG": "Copper (25,000 lb)", "MHG": "Micro Copper (2,500 lb)", "QC": "E-mini Copper (12,500 lb)",
    "CL": "WTI Crude Oil (1,000 bbl)", "MCL": "Micro WTI Crude Oil (100 bbl)", "QM": "E-mini Crude Oil (500 bbl)",
    "NG": "Henry Hub Natural Gas (10,000 MMBtu)", "MNG": "Micro Henry Hub Natural Gas (1,000 MMBtu)",
    "QG": "E-mini Natural Gas (2,500 MMBtu)",
    "BTC": "Bitcoin (5 BTC)", "MBT": "Micro Bitcoin (0.1 BTC)", "ETH": "Ether (50 ETH)", "MET": "Micro Ether (0.1 ETH)",
    "6E": "Euro FX (EUR 125,000)", "E7": "E-mini Euro FX (EUR 62,500)", "M6E": "Micro EUR/USD (EUR 12,500)",
    "6J": "Japanese Yen (JPY 12.5 million)", "J7": "E-mini Japanese Yen (JPY 6.25 million)",
    "MJY": "Micro JPY/USD (JPY 1.25 million)",
}
# Contract sizes in each family's unit (index points: dollars per point); checked against t1's q_B/q_S below.
SIZE = {"ES": 50, "MES": 5, "NQ": 20, "MNQ": 2, "RTY": 50, "M2K": 5, "YM": 5, "MYM": 0.5,
        "GC": 100, "MGC": 10, "QO": 50, "1OZ": 1, "SI": 5000, "SIL": 1000, "QI": 2500,
        "HG": 25000, "MHG": 2500, "QC": 12500, "CL": 1000, "MCL": 100, "QM": 500,
        "NG": 10000, "MNG": 1000, "QG": 2500, "BTC": 5, "MBT": 0.1, "ETH": 50, "MET": 0.1,
        "6E": 125000, "E7": 62500, "M6E": 12500, "6J": 12.5e6, "J7": 6.25e6, "MJY": 1.25e6}


def tex_rows(name):
    """Data rows of a generated LaTeX table: (panel, [cells]) with LaTeX minus signs normalised."""
    panel, rows = None, []
    for line in open(os.path.join(TABLES, name), encoding="utf-8"):
        line = line.strip()
        if "Panel A" in line:
            panel = "same"
        elif "Panel B" in line:
            panel = "coarse"
        if not line.endswith("\\\\") or line.startswith("\\multicolumn") or "&" not in line:
            continue
        cells = [c.strip().replace("$-$", "-").replace("--", "-") for c in line[:-2].split("&")]
        rows.append((panel, cells))
    return rows


def number(cell):
    return float(cell.replace(",", "").replace("+", ""))


def macros():
    out = {}
    for line in open(os.path.join(S.RESULTS, "numbers.tex"), encoding="utf-8"):
        m = re.match(r"\\newcommand\{\\(\w+)\}\{(.*)\}\s*$", line.strip())
        if m:
            out[m.group(1)] = m.group(2).replace("$-$", "-")
    return out


def ladders():
    spec = {}
    for panel, c in tex_rows("t1_ladders.tex"):
        if c[0] not in S.LADDERS:
            continue
        b, s = c[0].split("-")
        spec[c[0]] = dict(id=c[0], b=b, s=s, b_name=NAMES[b], s_name=NAMES[s], asset=c[1], tick=panel,
                          size_ratio=number(c[2]), tick_ratio=number(c[3]), days=int(c[4]),
                          vol_b=int(number(c[5])), vol_s=int(number(c[6])), notional_share=number(c[7]),
                          spread_b=number(c[8]), spread_s_own=number(c[9]), spread_s_b=number(c[10]),
                          midchg_b=int(number(c[11])), midchg_s=int(number(c[12])))
        assert abs(SIZE[b] / SIZE[s] - spec[c[0]]["size_ratio"]) < 1e-9, (c[0], "contract names disagree with t1")
        # Unrounded notional share from the same volumes (t1 rounds to 0.000 for 1OZ and MJY; the chart is log-x).
        d = spec[c[0]]
        eq = d["vol_s"] / d["size_ratio"]
        d["notional_share_exact"] = round(eq / (d["vol_b"] + eq), 6)
        assert abs(d["notional_share_exact"] - d["notional_share"]) <= 0.0005 + 1e-9, c[0]
    for panel, c in tex_rows("t2_is.tex"):
        if c[0] not in spec:
            continue
        v = [number(x) for x in c[1:10]]
        spec[c[0]].update(mid=dict(lo=v[0], hi=v[1], IS=v[2], CS=v[3], ILS=v[4]),
                          mic=dict(IS=v[5], CS=v[6], ILS=v[7]))
        assert abs(v[8] - spec[c[0]]["notional_share"]) < 1e-9, c[0]
    missing = [k for k, d in spec.items() if "mid" not in d]
    assert not missing and len(spec) == 21, (len(spec), missing)
    return [spec[k] for k in S.LADDERS]


def mechanisms():
    """t6: per small contract; upper panel cells are 'finer / coarser'."""
    out = []
    t_re = re.compile(r"([-+]?[\d.]+) \(([-+]?[\d.]+)\)")
    for _, c in tex_rows("t6_mechanisms.tex"):
        if c[0] in ("", "Underlying"):
            continue
        smalls = [x.strip() for x in c[1].split("/")]
        parts = [[x.strip() for x in cell.split("/")] for cell in c[2:6]]
        moves = t_re.findall(c[6])
        for i, s in enumerate(smalls):
            out.append(dict(b=c[0], s=s, tick="coarse" if i == 1 else "same",
                            catch_up=float(parts[0][i]), pass_s_to_b=float(parts[1][i]),
                            pass_b_to_s=float(parts[2][i]), crosses_1ms=float(parts[3][i]),
                            b_move_60s=float(moves[i][0]), b_move_t=float(moves[i][1])))
    # GC-MGC appears twice in the upper panel (against QO and 1OZ); keep the first.
    seen, uniq = set(), []
    for r in out:
        if (r["b"], r["s"]) not in seen:
            seen.add((r["b"], r["s"]))
            uniq.append(r)
    return uniq


def within_pairs():
    md = S.parse_md(os.path.join(S.RESULTS, "paper_stats.md"))
    rows = S.section(md, "2. Within an underlying")[0]
    out = []
    for r in rows:
        if r["variant"] == "all" and r["grid"] == "1 ms":
            lo, hi = [float(x) for x in re.findall(r"[-+][\d.]+", r["95% block-bootstrap"])]
            out.append(dict(price="mid" if r["price"] == "mid" else "mic", underlying=r["underlying"],
                            pair=r["finer − coarser"], days=int(r["days"]), mean=float(r["mean"]), lo=lo, hi=hi))
    return out


def daily():
    ser = {}
    with open(os.path.join(S.RESULTS, "series.tsv"), encoding="utf-8") as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            if r["variant"] == "all" and r["grid"] == "1":
                key = r["ladder"] + ("|mid" if r["kind"] == "V" else "|mic")
                ser.setdefault(key, []).append([r["sd"], float(r["isS"])])
    return {k: sorted(v) for k, v in sorted(ser.items())}


DASH = "\u2013"   # en dash between the large and the small contract, as the portal writes pairs
MINUS = "\u2212"  # typographic minus in sentences


def pair(ladder_id):
    return ladder_id.replace("-", DASH)


def signed(text_value, plus=False):
    """Format a macro or table string for a sentence: LaTeX/ASCII minus -> typographic minus."""
    v = text_value.strip()
    if v.startswith("-"):
        return MINUS + v[1:]
    if plus and not v.startswith("+"):
        return "+" + v
    return v


def variants():
    """ta3: whole day, 08:30-15:00 Chicago time ('us') and the rest of the day ('overnight'), mid and micro."""
    out = {}
    for _, c in tex_rows("ta3_variants.tex"):
        if c[0] not in S.LADDERS:
            continue
        v = [number(x) for x in c[1:7]]
        out[c[0]] = dict(midquote=dict(whole=v[0], us=v[2], overnight=v[4]),
                         microprice=dict(whole=v[1], us=v[3], overnight=v[5]))
    assert len(out) == 21, len(out)
    return out


UNDERLYING = {"GC": "Gold", "SI": "Silver", "HG": "Copper", "CL": "Crude oil", "NG": "Natural gas"}
INDEX = {"ES": "S&P 500", "NQ": "Nasdaq-100", "RTY": "Russell 2000", "YM": "Dow"}
# Short pair names for the portal's scatter hover text.
PAIR_NAME = {
    "ES-MES": "S&P 500: E-mini vs Micro", "NQ-MNQ": "Nasdaq-100: E-mini vs Micro",
    "RTY-M2K": "Russell 2000: E-mini vs Micro", "YM-MYM": "Dow: E-mini vs Micro",
    "GC-MGC": "Gold: 100 oz vs 10 oz", "GC-QO": "Gold: 100 oz vs E-mini 50 oz", "GC-1OZ": "Gold: 100 oz vs 1 oz",
    "SI-SIL": "Silver: 5,000 oz vs 1,000 oz", "SI-QI": "Silver: standard vs E-mini",
    "HG-MHG": "Copper: standard vs Micro", "HG-QC": "Copper: standard vs E-mini",
    "CL-MCL": "Crude oil: standard vs Micro", "CL-QM": "Crude oil: standard vs E-mini",
    "NG-MNG": "Natural gas: standard vs Micro", "NG-QG": "Natural gas: standard vs E-mini",
    "BTC-MBT": "Bitcoin: standard vs Micro", "ETH-MET": "Ether: standard vs Micro",
    "6E-E7": "Euro FX: standard vs E-mini", "6E-M6E": "Euro FX: standard vs Micro",
    "6J-J7": "Japanese yen: standard vs E-mini", "6J-MJY": "Japanese yen: standard vs Micro",
}
ASSET_LABEL = {"Currency": "FX"}  # the portal's colour legend says FX
GROUP = {"ES": "Equity indices", "NQ": "Equity indices", "RTY": "Equity indices", "YM": "Equity indices",
         "BTC": "Crypto", "ETH": "Crypto"}

TERMS = [
    ("IS · information share", "Hasbrouck (1995). Share of the variance of the common efficient-price innovation "
     "that is attributed to the small contract. It depends on which price is ordered first, so there is a low and a "
     "high bound; IS is their midpoint."),
    ("CS · component share", "Gonzalo–Granger (1995). Weight of the small contract in the common permanent price "
     "component, from the error-correction speeds: which price the other one adjusts toward."),
    ("ILS · information leadership share", "Putniņš (2013). Combines IS and CS to ask which contract impounds new "
     "information first, separately from which one has less noise."),
    ("VECM", "Vector error-correction model of the two prices, 20 lags on a 1 ms grid of exchange TransactTime, "
     "estimated per session date. IS, CS and ILS come from it."),
    ("Midquote · microprice", "Midquote: (bid + ask) / 2. Microprice: bid + (ask − bid) × bid size / (bid size + "
     "ask size), using the sizes at the best prices, so it moves inside the spread when the queues change."),
    ("Notional share", "The small contract’s volume in large-contract equivalents, over the sum of both. 0.5 would "
     "be equal notional trading."),
    ("Tick k · coarser tick", "Tick of the small contract in ticks of the large one. Same tick: k = 1. Coarser tick "
     "(◆): k > 1, for example QO quotes on a grid 2.5 times wider than GC."),
    ("US hours · overnight", "US hours: grid points between 08:30 and 15:00 Chicago time, the regular hours of the "
     "US cash markets. Overnight: the rest of the Globex day."),
    ("0.5 line", "An even split of price discovery. Above it the small contract leads; below it the large one does."),
]


def main():
    m = macros()
    lad = ladders()
    var = variants()
    mech = mechanisms()
    within = within_pairs()
    days = daily()
    by_id = {d["id"]: d for d in lad}
    for k, d in by_id.items():  # ta3's whole-day columns are t2's IS
        assert var[k]["midquote"]["whole"] == d["mid"]["IS"] and var[k]["microprice"]["whole"] == d["mic"]["IS"], k
    n_under = len({d["b"] for d in lad})
    dates = sorted({sd for series in days.values() for sd, _ in series})
    assert len(dates) == 60, len(dates)
    first, last = dates[0], dates[-1]

    rankings = {price: {hours: sorted(({"pair": pair(k), "value": var[k][price][hours]} for k in S.LADDERS),
                                      key=lambda r: -r["value"])
                        for hours in ("whole", "us", "overnight")}
                for price in ("midquote", "microprice")}
    pairs = []
    for r in rankings["midquote"]["whole"]:
        d = by_id[r["pair"].replace(DASH, "-")]
        share = d["notional_share_exact"]  # unrounded, from t1's volumes (checked against t1 above)
        pairs.append({"pair": r["pair"], "asset": ASSET_LABEL.get(d["asset"], d["asset"]), "tick": d["tick"],
                      "name": PAIR_NAME[d["id"]], "tick_ratio": d["tick_ratio"], "trading_share": share,
                      "trading_share_pct": f"{100 * share:.1f}%" if share >= 0.01 else f"{100 * share:.2f}%"})

    ks = [("One", 1), ("Two", 2), ("TwoFive", 2.5), ("Four", 4), ("Five", 5)]
    simulation = {"truth": 0.5,  # both simulated contracts are equally informed by construction
                  "bars": [{"multiplier": k, "value": float(m["SimMidEqK" + n])} for n, k in ks]}

    fine = {}
    for price, key in (("midquote", "mid"), ("microprice", "mic")):
        rows = [{"label": f"{UNDERLYING[r['underlying']]}: {r['pair']}", "value": r["mean"]}
                for r in within if r["price"] == key]
        fine[price] = sorted(rows, key=lambda r: -r["value"])

    mrow = {(r["b"], r["s"]): r for r in mech}
    order = [("GC", "MGC"), ("GC", "QO"), ("GC", "1OZ"), ("SI", "SIL"), ("SI", "QI"), ("HG", "MHG"), ("HG", "QC"),
             ("CL", "MCL"), ("CL", "QM"), ("NG", "MNG"), ("NG", "QG"), ("ES", "MES"), ("NQ", "MNQ"), ("RTY", "M2K"),
             ("YM", "MYM"), ("BTC", "MBT"), ("ETH", "MET")]
    assert sorted(order) == sorted(mrow), "t6 rows changed"
    pass_rows = [{"label": f"{s} / {b}", "group": GROUP.get(b, "Metals and energy"),
                  "tick": by_id[f"{b}-{s}"]["tick"], "small": mrow[b, s]["pass_s_to_b"],
                  "large": mrow[b, s]["pass_b_to_s"], "catch": mrow[b, s]["catch_up"]} for b, s in order]

    gc = {s: mrow["GC", s] for s in ("MGC", "QO", "1OZ")}
    es, nq = mrow["ES", "MES"], mrow["NQ", "MNQ"]
    f3 = lambda x: f"{x:.3f}"
    f2 = lambda x: signed(f"{x:.2f}")
    t1 = lambda x: signed(f"{x:.1f}")
    hours = sorted(({"pair": f"{INDEX[b]} ({pair(b + '-' + s)})", "us": var[f"{b}-{s}"]["microprice"]["us"],
                     "overnight": var[f"{b}-{s}"]["microprice"]["overnight"]}
                    for b, s in (("ES", "MES"), ("NQ", "MNQ"), ("RTY", "M2K"), ("YM", "MYM"))),
                   key=lambda r: -(r["us"] - r["overnight"]))

    data = {
        "kpis": [
            {"value": f"{len(lad)} pairs", "label": f"Large and small contracts on {n_under} underlyings"},
            {"value": f"{len(dates)} days", "label": "Feb–Apr 2025 · CME Globex MDP 3.0 Feed A"},
            {"value": signed(m["BShareMicFETenfold"], plus=True),
             "label": "Microprice information share per tenfold rise in the small contract’s notional share"},
            {"value": f"{m['SimMidEqKOne']} → {m['SimMidEqKFive']}",
             "label": "Simulated midquote share with equal information, same tick vs a 5× coarser tick"},
        ],
        "terms": [{"term": t, "text": x} for t, x in TERMS],
        "findings": [
            {"title": "Leadership follows activity",
             "text": "The small contract leads when traders actually use it. A tenfold rise in its share of notional "
                     f"volume raises its information share by {m['BShareMidFETenfold']} with midquotes and "
                     f"{m['BShareMicFETenfold']} with microprices."},
            {"title": "A coarse tick hides information",
             "text": "Coarse-tick small contracts look uninformative with midquotes. A simulation with equally "
                     "informed contracts shows that much of that gap comes from the midquote itself; with a "
                     "microprice the tick coefficient halves."},
            {"title": "What remains is entangled with activity",
             "text": "With a spread control the remaining tick effect is not significant, and in the one underlying "
                     "where activity is matched, natural gas, it reverses. I do not claim the tick itself causes it."},
            {"title": "Small trades, fresh quotes",
             "text": "Signing each trade with the aggressor side from the Trade Summary messages, a typical "
                     "small-contract trade moves the large contract less than a large-contract trade of the same "
                     "notional. Where the small contract leads, it does so through many small trades and frequent "
                     "quote updates."},
        ],
        "pairs": pairs,
        "rankings": rankings,
        "simulation": simulation,
        "fine": fine,
        "tickNotes": [
            f"With the size-weighted microprice, the tick coefficient halves, from {signed(m['BTickMidFE'])} to "
            f"{signed(m['BTickMicFE'])} (date-clustered t of {m['DTickMicMidT']}).",
            f"Pooled with a spread control, the remaining microprice tick effect is {signed(m['BTickMicSp'])} "
            f"(Driscoll–Kraay t {signed(m['BTickMicSpDK'])}); without natural gas it is "
            f"{signed(m['LooTickSpMicNoNG'])} (t {signed(m['LooTickSpMicNoNGT'])}). These ladders cannot cleanly "
            "separate the tick effect from activity.",
        ],
        "passCaptions": {
            "small": "Share of the small contract's midquote moves that pass through to the large contract within 1 ms.",
            "large": "Share of the large contract's midquote moves that pass through to the small contract within 1 ms.",
            "catch": "Share of the small contract's aggressor trades that arrive while its midquote lags the large one "
                     "by at least half a large-contract tick and move it toward the large one.",
        },
        "patterns": [
            "Coarse-tick trades mostly catch up. When the small contract's midquote lags the large one's by at least "
            f"half a large-contract tick, {m['TwGCQO']}% of QO's aggressor trades move it toward GC, against "
            f"{m['TwGCMGC']}% for MGC.",
            "Only fine-tick quotes feed back. Gold's large-contract midquote moves pass through to MGC and QO at "
            f"similar rates within a millisecond ({f3(gc['MGC']['pass_b_to_s'])} and {f3(gc['QO']['pass_b_to_s'])}). "
            "The small contract's own moves pass through to GC only for the fine tick: "
            f"{f3(gc['MGC']['pass_s_to_b'])} for MGC, against {f3(gc['QO']['pass_s_to_b'])} for QO and "
            f"{f3(gc['1OZ']['pass_s_to_b'])} for 1OZ.",
            "A typical small trade says less. Sixty seconds after an aggressor trade of one to two large-contract "
            "equivalents, the large contract's midquote has moved less after a small-contract trade than after a "
            "large-contract trade of the same notional.",
        ],
        "impact": [
            {"value": f"{f2(es['b_move_60s'])} · {f2(nq['b_move_60s'])}",
             "label": "large-contract ticks, small trade minus large trade at 60 s: S&P 500 "
                      f"(t {t1(es['b_move_t'])}) and Nasdaq-100 (t {t1(nq['b_move_t'])})"},
            {"value": f"{signed(m['ImpBigESMES'], plus=True)} · {signed(m['ImpBigNQMNQ'], plus=True)}",
             "label": "the same for rare small trades of 25 large-contract equivalents or more "
                      f"(t {m['ImpBigESMEST']} and {m['ImpBigNQMNQT']})"},
        ],
        "pass": pass_rows,
        "hours": hours,
        "btc": {
            "before": float(m["ISPreBTCMBT"]), "after": float(m["ISPostBTCMBT"]),
            "beforeDays": int(m["NPreBTCMBT"]), "afterDays": int(m["NPostBTCMBT"]),
            "split": "2025-02-28",
            "text": "Midquote information share of MBT. At the February expiry, the Bitcoin ladder switches from the "
                    "second month to the front month.",
        },
        "daily": {k: v for k, v in days.items()},
        "robustness": "The checks cover regular trading hours only, other lags and grids, dropping one underlying at "
                      "a time, front-month contracts only (from 3 March), and midquote vs microprice. The share result "
                      "and the midquote–microprice gap are stable across them. The sign of the remaining tick effect "
                      "is not.",
        "method": [
            "For each ladder (large contract B, small contract S) and date, use the expiry with the largest B volume.",
            "Fit a bivariate VECM on a 1 ms grid of exchange timestamps. Report the midpoint of the Hasbrouck "
            "information-share bounds, with Gonzalo–Granger component shares and Putniņš ILS.",
            "Do everything twice: with midquotes and with a size-weighted microprice, which moves with the queues "
            "inside the spread.",
            "Regressions use date-clustered and Driscoll–Kraay errors, leave-one-out by underlying, and a "
            "moving-block bootstrap.",
            "A Monte Carlo, run through the same estimator as the data, calibrates how much information share a "
            "coarse tick removes mechanically when S and B are equally informed.",
        ],
        "pipeline": [
            "Yicheng’s C decoder uses CME’s SBE schema and checks sequence numbers by channel. His book builder "
            "tracks gaps and validity at each price level independently of the team’s Python pipeline.",
            "Exchange timestamps align each pair on 1, 10, 100 and 1000 ms grids. Python scripts produce the tables "
            "and figures from the estimates.",
            "The study’s contract list does not include every expiry: the February Bitcoin and Ether contracts and the "
            "March crude oil, natural gas and copper contracts are missing from it. On those dates the ladder uses the "
            "next expiry.",
        ],
        "enano": {
            "predictions": [
                "Activity. If leadership follows activity, E-nano's information share should track its share of "
                "notional volume, rung by rung.",
                "Tick. Whether E-nano keeps the Micro's tick decides whether the coarse-tick bias applies to it at all.",
                "Design. The same pipeline extends to three legs: a three-price VECM per index and day, and Trade "
                "Summary signing for every rung.",
                "Data. The course captures end in April 2025, before the launch, so this needs captures from after "
                "24 August 2026.",
            ],
        },
        "limitations": [
            f"{len(dates)} trading days on Feed A only. Packet loss is possible, so the pipeline reports coverage "
            "rather than assuming the book is whole.",
            "Bitcoin shows the answer can depend on the contract month.",
            "Information shares are only partly identified when both contracts update almost at once, as in the "
            f"S&P 500 pair (E-mini vs Micro midquote share {f3(by_id['ES-MES']['mid']['IS'])}).",
            "The microprice has its own noise, so the simulation brackets the tick bias rather than removing it.",
            "The tick effect is identified within only five underlyings, and in natural gas, where activity is "
            "matched, it points the other way.",
            "No trader identities; the ten-level book hides depth beyond ten levels, and implied liquidity is excluded.",
        ],
        "table": [{"pair": pair(d["id"]), "large": d["b_name"], "small": d["s_name"], "asset": ASSET_LABEL.get(d["asset"], d["asset"]),
                   "notional": d["notional_share"], "k": d["tick_ratio"], "lo": d["mid"]["lo"], "hi": d["mid"]["hi"],
                   "is_mid": d["mid"]["IS"], "cs_mid": d["mid"]["CS"], "ils_mid": d["mid"]["ILS"],
                   "is_mic": d["mic"]["IS"]} for d in lad],
        "attribution": {
            "author": "Yicheng Yang", "title": "Who discovers prices on a CME contract-size ladder?",
            "github": "https://github.com/YichengYang-Ethan/cme-ladder-price-discovery", "claude": None,
            "text": "Yicheng Yang · University of Illinois Urbana-Champaign · FIN 556 Group 4 · Fall 2026. Yang "
                    "directed AI coding assistants in writing parts of the code and text. The team uses UIUC academic "
                    "CME Globex captures from /db_pcaps/. Yang credits AMD and Supermicro for compute. The course "
                    "license covers the packet captures. Only aggregated statistics are shared. Code, results and "
                    "paper: research/ladders/ in this repository; build/make_portal.py writes this file.",
        },
        "source": f"research/ladders/paper (tables/, results/), session dates {first} to {last}; "
                  "regenerate with: cd research/ladders/paper && python3 build/make_tables.py && "
                  "python3 build/make_portal.py",
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    print(f"wrote {os.path.relpath(OUT, REPO)}: {len(lad)} ladders, {len(pass_rows)} trade rows, "
          f"{len(within)} paired comparisons, {sum(map(len, days.values()))} daily values")


if __name__ == "__main__":
    main()
