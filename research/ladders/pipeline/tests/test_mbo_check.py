#!/usr/bin/env python3
"""Test of tools/mbo_check.py on a synthetic pcap: an order book that agrees with the MBP levels,
then one level with an order the MBO stream never announced.

Run: python3 tests/test_mbo_check.py   (needs build/mdp3x)
"""
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_mdp3x import BIN, NS, book46_mbo, book47, check, frame, mdp, pcap, trade48_mbo  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = 5002


def main():
    f = [
        book46_mbo(NS + 1, [(6000.25, 5, S, 1, 1, 1, 0, b"0")], [(1, 11, 5, 1, 0)]),                 # ok
        book46_mbo(NS + 2, [(6000.25, 8, S, 2, 2, 1, 1, b"0")], [(2, 12, 3, 1, 0)]),                 # ok
        book47(NS + 3, [(3, 13, 5990.00, 4, S, 0, b"0")]),                                          # deep order
        trade48_mbo(NS + 4, [(6000.25, 5, S, 3, 2, 2, 7)], [(1, 5), (99, 5)]),                       # 1 known fill
        book46_mbo(NS + 5, [(6000.25, 3, S, 4, 1, 1, 1, b"0")], [(1, 11, 0, 1, 2)]),                 # ok
        book46_mbo(NS + 6, [(6000.25, 0, S, 5, 0, 1, 2, b"0")], [(2, 12, 0, 1, 2)]),                 # delete ok
        book46_mbo(NS + 7, [(5990.00, 4, S, 6, 1, 1, 0, b"0")], []),                                 # refill ok
        book46_mbo(NS + 8, [(6001.00, 10, S, 7, 2, 1, 0, b"1")], [(7, 17, 10, 1, 0)]),               # 1 order short
        book46_mbo(NS + 9, [(6001.00, 12, S, 8, 3, 1, 1, b"1")], [(50, 1, 2, 1, 1)]),                # unknown update
    ]
    data = pcap([frame(14310, mdp(100 + i, [m])) for i, m in enumerate(f)])
    with tempfile.TemporaryDirectory() as tmp:
        sids = os.path.join(tmp, "sids.txt")
        open(sids, "w").write(f"{S}\n")
        pre = os.path.join(tmp, "x")
        subprocess.run([BIN, "extract", "--sids", sids, "--mbo", "--out", pre], input=data, check=True,
                       capture_output=True)
        p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "mbo_check.py"), "--sids", str(S),
                            "--mdp3x", BIN, pre], capture_output=True, text=True)
        print(p.stderr.strip())
        check(p.returncode == 0, "mbo_check.py exit")
        hdr, row = [l.split("\t") for l in p.stdout.strip().split("\n")]
        r = dict(zip(hdr, row))
        check((r["n46"], r["n47"], r["n48"]) == ("6", "1", "2"), "order entries by template: 6, 1, 2")
        check((r["cmp"], r["cmp_ok"], r["cnt_bad"], r["qty_bad"]) == ("6", "4", "2", "0"),
              "6 MBP levels checked, 4 agree, 2 short of orders")
        check(r["bad_fewer_orders"] == "2" and r["bad_with_inferred"] == "1", "mismatches: fewer orders, 1 with an inferred order")
        check((r["del_cmp"], r["del_ok"]) == ("1", "1"), "deleted level is empty in the order book")
        check((r["fills"], r["fills_known"]) == ("2", "1"), "2 fills, 1 of a known resting order")
        check(r["unknown_upd"] == "1" and r["live_end"] == "3" and r["inferred_end"] == "1",
              "unknown update inferred; 3 live orders at the end")
        p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "mbo_check.py"), "--sids", str(S),
                            "--warm", "1", "--mdp3x", BIN, pre], capture_output=True, text=True)
        r = dict(zip(*[l.split("\t") for l in p.stdout.strip().split("\n")]))
        check(r["cmp"] == "0" and r["n46"] == "6", "--warm 1: the only file builds state but is not scored")
    print("all tests passed")


if __name__ == "__main__":
    main()
