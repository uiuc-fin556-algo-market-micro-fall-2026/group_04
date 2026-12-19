#!/usr/bin/env python3
"""Summarize `mdp3x discover` outputs (stdlib only, runs on the VM's stripped Python).

Usage: python3 tools/summarize_discover.py DISC_DIR [--top 8] [--ports 14310,14344]

Prints, per UDP port: packets, gaps, template mix, and the most traded SecurityIDs with
symbol (from instrument definitions, if any were captured) and last trade price.
"""
import collections
import glob
import os
import sys

TEMPLATES = ["T4", "T30", "T46", "T47", "T48", "T52", "T54", "T56"]


def main():
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    disc = args[0]
    top = int(args[args.index("--top") + 1]) if "--top" in args else 8
    only = set(args[args.index("--ports") + 1].split(",")) if "--ports" in args else None

    # P row: pkts, msgs, bytes, gaps, missing, backwards, resets, then 8 template counts
    ports = collections.defaultdict(lambda: [0] * 15)
    sids = {}
    secdef = {}
    files = sorted(glob.glob(os.path.join(disc, "*.tsv")))
    for path in files:
        for line in open(path):
            r = line.rstrip("\n").split("\t")
            if r[0] == "P":
                acc = ports[r[1]]
                for i, v in enumerate(r[2:]):
                    acc[i] += int(v)
            elif r[0] == "S":
                port, sid = r[1], int(r[2])
                book, outright, implied, trades, vol, snaps = map(int, r[3:9])
                s = sids.setdefault(sid, {"port": port, "book": 0, "outright": 0, "trades": 0, "vol": 0,
                                          "snaps": 0, "px": None, "last_ns": 0})
                s["book"] += book
                s["outright"] += outright
                s["trades"] += trades
                s["vol"] += vol
                s["snaps"] += snaps
                if float(r[9]) >= 0 and int(r[11]) >= s["last_ns"]:
                    s["px"], s["last_ns"] = float(r[9]), int(r[11])
            elif r[0] == "D":
                secdef[int(r[3])] = {"symbol": r[4], "group": r[5], "asset": r[6], "type": r[7],
                                     "mmy": r[8], "tick": r[9], "tmpl": r[2]}
    print(f"files: {len(files)}   ports: {len(ports)}   SecurityIDs seen: {len(sids)}   secdefs: {len(secdef)}")
    by_port = collections.defaultdict(list)
    for sid, s in sids.items():
        by_port[s["port"]].append((s["vol"], s["book"], sid))
    for port in sorted(ports, key=int):
        if only and port not in only:
            continue
        p = ports[port]
        mix = " ".join(f"{t}={p[7 + i]}" for i, t in enumerate(TEMPLATES) if p[7 + i])
        print(f"\nport {port}  pkts={p[0]} msgs={p[1]} gaps={p[3]} missing={p[4]} back={p[5]} resets={p[6]}  {mix}")
        for vol, book, sid in sorted(by_port.get(port, []), reverse=True)[:top]:
            s, d = sids[sid], secdef.get(sid, {})
            label = f"{d.get('symbol', '?'):<12} {d.get('group', ''):<4} {d.get('type', ''):<5} {d.get('mmy', ''):<7} tick={d.get('tick', '?')}"
            pxs = f"{s['px']:.6g}" if s["px"] is not None else "-"
            print(f"   sid {sid:<10} vol={vol:<9} trades={s['trades']:<8} book={book:<9} "
                  f"outright={s['outright']:<9} snaps={s['snaps']:<6} last={pxs:<12} {label}")


if __name__ == "__main__":
    main()
