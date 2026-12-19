#!/usr/bin/env python3
"""Request file for mdp3q (--req) from the stage-5 pairs trades: one phantom per leg at entry and exit.

Usage: python3 analysis/pairs_req.py [--alias GOLD=GC,...] TRADES_SELECTED_TSV OUT_PREFIX [RULE]

TRADES_SELECTED_TSV is strategy_grid.py's trades_selected.tsv (rule, unit, session_date, t_sig, t_in,
t_out, pos, gross_bps, cost_bps, net_bps; times in UTC seconds; pos = position in leg A of unit "A/B",
leg B holds -pos). RULE defaults to pairs|us|L12|k3|H60|converge; a trade listed twice (the rule picked
as primary and secondary) is kept once. --alias renames a leg's product in the requests (stage 5's GOLD was
a day-by-day mix of GC and MGC; the execution study uses GC). RTY stays RTY: the requests name the true
E-mini, which the pairs study extracts separately (stage 5's "RTY" series was the Micro M2K).

Writes OUT_PREFIX.req, lines "req_id product t_ns side" (side 1 buy, -1 sell), and OUT_PREFIX.map.tsv
(req_id, trade, rule, unit, session_date, leg, prod, phase, side, t_in, t_out, pos, gross_bps,
cost_bps, net_bps). req_id = 4 * trade + k with k = 0 leg A entry, 1 leg B entry, 2 leg A exit, 3 leg B exit.
"""
import sys

RULE = "pairs|us|L12|k3|H60|converge"


def main():
    args = sys.argv[1:]
    alias = {}
    if args[:1] == ["--alias"]:
        alias = dict(x.split("=") for x in args[1].split(","))
        args = args[2:]
    if len(args) not in (2, 3):
        sys.exit(__doc__)
    path, out = args[0], args[1]
    rule = args[2] if len(args) == 3 else RULE
    rows = [l.rstrip("\n").split("\t") for l in open(path)]
    ix = {k: i for i, k in enumerate(rows[0])}
    seen, trades = set(), []
    for r in rows[1:]:
        if r[ix["rule"]] != rule:
            continue
        key = (r[ix["unit"]], r[ix["t_in"]])
        if key in seen:
            continue
        seen.add(key)
        trades.append(r)
    trades.sort(key=lambda r: (float(r[ix["t_in"]]), r[ix["unit"]]))
    with open(out + ".req", "w") as fq, open(out + ".map.tsv", "w") as fm:
        fm.write("req_id\ttrade\trule\tunit\tsession_date\tleg\tprod\tphase\tside\tt_in\tt_out\tpos\tgross_bps"
                 "\tcost_bps\tnet_bps\n")
        for n, r in enumerate(trades):
            a, b = (alias.get(x, x) for x in r[ix["unit"]].split("/"))
            pos = float(r[ix["pos"]])
            s = 1 if pos > 0 else -1
            t_in, t_out = float(r[ix["t_in"]]), float(r[ix["t_out"]])
            for k, (leg, prod, phase, side, t) in enumerate((("A", a, "entry", s, t_in), ("B", b, "entry", -s, t_in),
                                                              ("A", a, "exit", -s, t_out), ("B", b, "exit", s, t_out))):
                rid = 4 * n + k
                fq.write(f"{rid} {prod} {int(round(t * 1e9))} {side}\n")
                fm.write("\t".join(str(v) for v in (rid, n, rule, r[ix["unit"]], r[ix["session_date"]], leg, prod, phase,
                                                     side, r[ix["t_in"]], r[ix["t_out"]], r[ix["pos"]], r[ix["gross_bps"]],
                                                     r[ix["cost_bps"]], r[ix["net_bps"]])) + "\n")
    print(f"pairs_req: {len(trades)} trades, {4 * len(trades)} requests -> {out}.req", file=sys.stderr)


if __name__ == "__main__":
    main()
