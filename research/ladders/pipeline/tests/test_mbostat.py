#!/usr/bin/env python3
"""Known-answer test of build/mbostat (needs build/mbostat, build/mdp3x and zstd).

Run: python3 tests/test_mbostat.py
"""
import os
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MBO = struct.Struct("<QQqIiIiQQHBBcBBB")
NS = 10**9
D0 = 20122 * 86400 * NS          # 2025-02-03 00:00 UTC
T = D0 + 3600 * NS
FAILS = []


def r(ts, src, action, qty, sid=10, seq=1, tx=None, flags=0, port=14310):
    return MBO.pack(ts, tx if tx is not None else ts, 100 * NS, seq, sid, 0, qty, 1, 0, port, src, action, b"0", 0, 0,
                    flags)


def group(ts, seq, qtys, sid=10, flags=(), tx=None, port=14310):
    return [r(ts, 48, 0, q, sid=sid, seq=seq, flags=1 if i in flags else 0, tx=tx, port=port)
            for i, q in enumerate(qtys)]


def write(path, recs):
    raw = path + ".bin"
    open(raw, "wb").write(b"".join(recs))
    with open(raw, "rb") as fi, open(path, "wb") as fo:
        p1 = subprocess.Popen([os.path.join(ROOT, "build", "mdp3x"), "pack", "--rec", "64"], stdin=fi,
                              stdout=subprocess.PIPE)
        subprocess.run(["zstd", "-q", "-c"], stdin=p1.stdout, stdout=fo, check=True)
        p1.wait()
        assert p1.returncode == 0


def main():
    f1 = [r(D0 - NS, 47, 0, 9),                                  # before the date: ignored
          r(T, 47, 0, 1), r(T, 46, 0, 7), r(T, 47, 0, 150), r(T, 46, 1, 3), r(T, 47, 2, 3),
          r(T, 47, 0, 4, sid=99)]                                 # untracked SID
    f1 += group(T + 1 * NS, 5, [5, 2, 3])                        # one message: aggressor 5 = 2 + 3
    f1 += [r(T + 1 * NS, 46, 1, 2)]                              # book record closes the group
    f1 += group(T + 2 * NS, 6, [4, 4, 2, 1, 1])                  # two messages in one packet
    f1 += group(T + 3 * NS, 7, [5, 2, 2])                        # does not add up: bad
    f1 += group(T + 4 * NS, 8, [3, 3], flags=(1,))               # SecurityID ambiguous: bad
    f1 += group(T + 5 * NS, 9, [6])                              # no passive order: bad
    f1 += group(T + 6 * NS, 10, [2, 2], sid=99)                  # untracked SID
    # a bad run next to a good one with the same packet: kept apart by a book record, TransactTime or port
    f1 += group(T + 7 * NS, 12, [5, 2, 2]) + [r(T + 7 * NS, 46, 1, 2)] + group(T + 7 * NS, 12, [3, 3])
    f1 += group(T + 8 * NS, 13, [5, 2, 2], tx=T + 8 * NS) + group(T + 8 * NS, 13, [3, 3], tx=T + 8 * NS + 1)
    f1 += group(T + 9 * NS, 14, [5, 2, 2]) + group(T + 9 * NS, 14, [3, 3], port=14318)
    f2 = group(D0 + 23 * 3600 * NS, 11, [1, 1])                  # after 22:00 UTC: next session date
    with tempfile.TemporaryDirectory() as root:
        p1, p2 = os.path.join(root, "a.mbo.pk.zst"), os.path.join(root, "b.mbo.pk.zst")
        write(p1, f1)
        write(p2, f2)
        sids = os.path.join(root, "sids.txt")
        open(sids, "w").write("# sid group\n10 XX\n")
        out = os.path.join(root, "o.tsv")
        subprocess.run([os.path.join(ROOT, "build", "mbostat"), "--sids", sids, "--date", "20250203", "--out", out,
                        p1, p2], check=True, capture_output=True)
        rows = {tuple(l.split("\t")[1:3]): [float(x) for x in l.rstrip("\n").split("\t")[3:]] for l in open(out)}
    want = {("2025-02-03", "10"): [3, 158, 1, 0, 0, 1, 0, 0, 1, 1, 3, 6, 20, 0, 1, 5, 0, 0, 0, 0, 8, 20, 11, 6],
            ("2025-02-04", "10"): [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 0, 0, 0, 0, 0, 0, 1, 1, 1, 0]}
    if sorted(rows) != sorted(want):
        FAILS.append("keys")
        print("FAIL keys", sorted(rows))
    for k, w in want.items():
        if rows.get(k) != [float(x) for x in w]:
            FAILS.append(str(k))
            print(f"FAIL {k}: got {rows.get(k)} want {w}")
    if FAILS:
        print(f"{len(FAILS)} FAILED")
        sys.exit(1)
    print("all mbostat tests passed")


if __name__ == "__main__":
    main()
