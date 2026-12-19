#!/usr/bin/env python3
"""Write the research portal's F2 data (research-portal/portal/data/ladder_study.json) from the paper's results.
Run from paper/ after make_tables.py:
    python3 build/make_tables.py && python3 build/make_portal.py

Every number in the JSON is copied from a file that make_tables.py or the VM runs wrote:
  tables/t1_ladders.tex      contract specifications and activity per ladder
  tables/t2_is.tex           IS bounds, IS, CS and ILS of the small contract (midquote and microprice)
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
OUT = os.path.join(REPO, "research-portal", "portal", "data", "ladder_study.json")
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


def main():
    m = macros()
    ks = [("One", 1), ("Two", 2), ("TwoFive", 2.5), ("Four", 4), ("Five", 5)]
    data = dict(
        source="research/ladders (Yicheng Yang): C decoder and book builder on the course's CME Globex MDP 3.0 "
               "pcaps, 60 session dates 2025-02-03 to 2025-04-30; built by research/ladders/paper/build/make_portal.py",
        sample=dict(first="2025-02-03", last="2025-04-30", days=60),
        headline=dict(slope_mid=float(m["BShareMidFETenfold"]), slope_mic=float(m["BShareMicFETenfold"]),
                      btc_split="2025-02-28", btc_pre_days=int(m["NPreBTCMBT"]),
                      btc_pre_is=float(m["ISPreBTCMBT"]), btc_post_is=float(m["ISPostBTCMBT"]),
                      catch_up_qo=int(m["TwGCQO"]), catch_up_mgc=int(m["TwGCMGC"]),
                      tick_coef_mid=float(m["BTickMidFE"]), tick_coef_mic=float(m["BTickMicFE"])),
        simulation=dict(tick_ratio=[k for _, k in ks],
                        truth=[float(m["SimFEqK" + n]) for n, _ in ks],
                        midquote=[float(m["SimMidEqK" + n]) for n, _ in ks]),
        ladders=ladders(), pairs=within_pairs(), mechanisms=mechanisms(), daily=daily(),
    )
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, sort_keys=False)
        fh.write("\n")
    print(f"wrote {os.path.relpath(OUT, REPO)}: {len(data['ladders'])} ladders, {len(data['mechanisms'])} "
          f"mechanism rows, {len(data['pairs'])} paired comparisons, {sum(map(len, data['daily'].values()))} daily values")


if __name__ == "__main__":
    main()
