#!/usr/bin/env python3
"""Front-month table for a relabelled SecurityID config (sids_v3), from mdp3book bucket files.

Usage: python3 analysis/front_fix.py SIDS_V3 FRONT_OLD OUT_FRONT [--alias M2K=RTY:OLD_SID=NEW_SID,...] BKT_FILE...

The CME instrument definitions (template 54, read 2026-12-04) show that the IDs labelled RTYH5/RTYM5 in
sids_v2g are the Micro E-mini Russell 2000 (M2KH5/M2KM5) and that the four "GC or MGC" IDs are two GC
and two MGC contracts. sids_v3 carries the true contract names, so products become M2K, GC and MGC.

Same rule as clock.py: per (product, session date), session dates Monday-Friday only, the SecurityID
with the most traded volume is the front month; thin = front volume < 20% of the product's median.
Buckets are deduplicated by (sid, bucket time). Products present in FRONT_OLD under the same IDs must come
out identical (checked and reported).

--alias M2K=RTY:42005649=42001620,42000774=42009162 adds rows for product RTY on every M2K session date,
with the M2K ID mapped to the E-mini ID (same expiry, same roll), volume nan, thin as M2K. Those IDs are
extracted separately (port 14318) for the pairs execution study.
"""
import datetime as dt
import statistics
import sys
from collections import defaultdict

from clock import load_config, session_date


def main():
    args = sys.argv[1:]
    if len(args) < 4:
        sys.exit(__doc__)
    sids_path, old_path, out_path = args[:3]
    rest = args[3:]
    alias = None
    if rest and rest[0] == "--alias":
        alias = rest[1]
        rest = rest[2:]
    cfg = load_config(sids_path)
    vol = {}
    for path in rest:
        with open(path) as f:
            hdr = f.readline().rstrip("\n").split("\t")
            ix = {k: i for i, k in enumerate(hdr)}
            for line in f:
                r = line.rstrip("\n").split("\t")
                sid = int(r[ix["sid"]])
                if sid in cfg:
                    vol[(sid, int(r[ix["t"]]))] = float(r[ix["vol"]])
    day = defaultdict(float)
    for (sid, t), v in vol.items():
        day[(sid, session_date(t))] += v
    front = {}
    for (sid, sd), v in day.items():
        if sd.weekday() >= 5:
            continue
        key = (cfg[sid]["product"], sd)
        if key not in front or v > front[key][1]:
            front[key] = (sid, v)
    med = {p: statistics.median(v for (q, _), (_, v) in front.items() if q == p) for p in {k[0] for k in front}}
    thin = {k for k, (_, v) in front.items() if v < 0.2 * med[k[0]]}
    rows = [(p, sd, sid, cfg[sid]["contract"], f"{v:.0f}", int((p, sd) in thin)) for (p, sd), (sid, v) in front.items()]
    if alias:
        src_dst, idmap = alias.split(":")
        src, dst = src_dst.split("=")
        m = {int(a): int(b) for a, b in (x.split("=") for x in idmap.split(","))}
        for (p, sd, sid, con, v, th) in list(rows):
            if p == src and sid in m:
                rows.append((dst, sd, m[sid], dst + con[len(src):], "nan", th))
    rows.sort(key=lambda r: (r[0], r[1]))
    with open(out_path, "w") as f:
        f.write("product\tsession_date\tsid\tcontract\tvolume\tthin\n")
        for r in rows:
            f.write("\t".join(str(x) for x in r) + "\n")
    old = {}
    with open(old_path) as f:
        f.readline()
        for line in f:
            p, sd, sid, con, v, th = line.rstrip("\n").split("\t")
            old[(p, sd)] = (int(sid), th)
    new = {(r[0], str(r[1])): (r[2], str(r[5])) for r in rows}
    same = diff = 0
    for (p, sd), v in old.items():
        if (p, sd) in new:
            if new[(p, sd)] == v:
                same += 1
            else:
                diff += 1
                print(f"front_fix: differs from old: {p} {sd} old {v} new {new[(p, sd)]}", file=sys.stderr)
    prods = defaultdict(int)
    for r in rows:
        prods[r[0]] += 1
    print(f"front_fix: {len(rows)} rows ({', '.join(f'{p} {n}' for p, n in sorted(prods.items()))}); "
          f"vs old: {same} identical, {diff} different", file=sys.stderr)


if __name__ == "__main__":
    main()
