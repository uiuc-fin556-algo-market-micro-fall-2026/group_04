#!/usr/bin/env python3
"""Pair file for pairlab: futures on the same underlying and expiry that differ in contract size.

Usage: python3 analysis/pairs_build.py OUT SIDS_FILE...

SIDS files: "sid group contract tick_raw display [note]" (contract = CME symbol, e.g. MGCJ5: asset + month code +
year digit). Every larger contract B is paired with each smaller contract S of its ladder that has the same
maturity code. Size ratios (contract size of B / S) are from the CME contract specifications:
  ES/MES, NQ/MNQ, RTY/M2K, YM/MYM 10 (index multipliers $50/$5, $20/$2, $50/$5, $5/$0.50)
  GC 100 oz: QO 50 oz (2), MGC 10 oz (10), 1OZ 1 oz (100); SI 5000 oz: QI 2500 (2), SIL 1000 (5)
  HG 25000 lb: QC 12500 (2), MHG 2500 (10); CL 1000 bbl: QM 500 (2), MCL 100 (10)
  NG 10000 MMBtu: QG 2500 (4), MNG 1000 (10); 6E EUR 125000: E7 62500 (2), M6E 12500 (10)
  6J JPY 12.5M: J7 6.25M (2), MJY 1.25M (10); BTC 5 BTC: MBT 0.1 (50); ETH 50 ETH: MET 0.1 (500)
Output lines: LADDER:MAT sidB sidS ratio tickB dispB tickS dispS (LADDER = B-S, MAT = maturity code).
"""
import sys

LADDERS = {
    "ES": [("MES", 10)], "NQ": [("MNQ", 10)], "RTY": [("M2K", 10)], "YM": [("MYM", 10)],
    "GC": [("QO", 2), ("MGC", 10), ("1OZ", 100)], "SI": [("QI", 2), ("SIL", 5)],
    "HG": [("QC", 2), ("MHG", 10)], "CL": [("QM", 2), ("MCL", 10)], "NG": [("QG", 4), ("MNG", 10)],
    "6E": [("E7", 2), ("M6E", 10)], "6J": [("J7", 2), ("MJY", 10)], "BTC": [("MBT", 50)], "ETH": [("MET", 500)],
}


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    out, files = sys.argv[1], sys.argv[2:]
    inst = {}
    for path in files:
        for line in open(path):
            f = line.split()
            if not f or f[0].startswith("#") or len(f) < 5:
                continue
            con = f[2]
            if len(con) < 3 or con.endswith("?"):
                continue
            key = (con[:-2], con[-2:])
            if key in inst and inst[key][0] != f[0]:
                sys.exit(f"pairs_build: {con} has two SecurityIDs ({inst[key][0]}, {f[0]})")
            inst[key] = (f[0], float(f[3]), float(f[4]))
    lines = []
    for (asset, mat), (sid, tick, disp) in sorted(inst.items()):
        for small, ratio in LADDERS.get(asset, []):
            s = inst.get((small, mat))
            if s:
                lines.append(f"{asset}-{small}:{mat}\t{sid}\t{s[0]}\t{ratio}\t{tick:.9g}\t{disp:.9g}\t{s[1]:.9g}\t{s[2]:.9g}")
    with open(out, "w") as fo:
        fo.write("# name sidB sidS ratio tickB dispB tickS dispS (analysis/pairs_build.py)\n")
        fo.write("\n".join(lines) + "\n")
    print(f"pairs_build: {len(lines)} pairs -> {out}")


if __name__ == "__main__":
    main()
