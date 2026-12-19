#!/usr/bin/env python3
"""Known-answer test of analysis/front_fix.py: front month by session-date volume, duplicate buckets counted
once, weekends dropped, thin flag, RTY alias rows, and the comparison with an old front table."""
import datetime as dt
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def ts(day, hour):
    return int(dt.datetime(2025, 3, day, hour, tzinfo=dt.timezone.utc).timestamp())


def main():
    with tempfile.TemporaryDirectory() as d:
        cfg = os.path.join(d, "sids.txt")
        with open(cfg, "w") as f:
            f.write("# sid group contract tick display note\n"
                    "1  ES  ESH5  25  0.01  .\n2  ES  ESM5  25  0.01  .\n"
                    "3  NQ  M2KH5  10  0.01  .\n4  NQ  M2KM5  10  0.01  .\n")
        # session date = date(UTC + 2 h): 3/3 23:00 UTC belongs to 3/4
        rows = [(ts(3, 15), 1, 100), (ts(3, 15), 2, 10), (ts(3, 15), 3, 50),
                (ts(3, 23), 1, 5), (ts(3, 23), 2, 300),              # session 3/4: ESM5 300 vs ESH5 5
                (ts(4, 15), 3, 1), (ts(4, 15), 4, 2),                 # session 3/4: M2KM5 thin (2 < 0.2 * 30)
                (ts(5, 15), 2, 400), (ts(5, 15), 4, 30),
                (ts(8, 15), 1, 999)]                                  # session 3/8 is a Saturday
        b1, b2 = os.path.join(d, "a.bkt.tsv"), os.path.join(d, "b.bkt.tsv")
        for path, part in ((b1, rows), (b2, rows[3:5])):              # b2 repeats two buckets
            with open(path, "w") as f:
                f.write("t\tsid\tvol\n")
                for t, sid, v in part:
                    f.write(f"{t}\t{sid}\t{v}\n")
        old = os.path.join(d, "old.tsv")
        with open(old, "w") as f:
            f.write("product\tsession_date\tsid\tcontract\tvolume\tthin\n"
                    "ES\t2025-03-03\t1\tESH5\t100\t0\nES\t2025-03-04\t1\tESH5\t5\t0\n")
        out = os.path.join(d, "front.tsv")
        p = subprocess.run([sys.executable, os.path.join(REPO, "analysis", "front_fix.py"), cfg, old, out,
                            "--alias", "M2K=RTY:3=13,4=14", b1, b2], capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
        got = [l.rstrip("\n").split("\t") for l in open(out)][1:]
        want = [["ES", "2025-03-03", "1", "ESH5", "100", "0"], ["ES", "2025-03-04", "2", "ESM5", "300", "0"],
                ["ES", "2025-03-05", "2", "ESM5", "400", "0"],
                ["M2K", "2025-03-03", "3", "M2KH5", "50", "0"], ["M2K", "2025-03-04", "4", "M2KM5", "2", "1"],
                ["M2K", "2025-03-05", "4", "M2KM5", "30", "0"],
                ["RTY", "2025-03-03", "13", "RTYH5", "nan", "0"], ["RTY", "2025-03-04", "14", "RTYM5", "nan", "1"],
                ["RTY", "2025-03-05", "14", "RTYM5", "nan", "0"]]
        assert got == want, "\n".join("\t".join(r) for r in got)
        assert "1 identical, 1 different" in p.stderr, p.stderr
    print("test_front_fix: ok")


if __name__ == "__main__":
    main()
