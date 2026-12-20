"""Roll date of a futures pair, from the data: the first weekday on which the next contract trades more than the
front contract and goes on doing so.

    python scripts/roll_date.py --entries /dev/shm/jf/entries --root /db_pcaps/glbx_pcaps \\
        --dates 20250203-20250430 --front ESH5:5002 --next ESM5:4916 --workers 24 [--out volumes.csv]

The volume of a contract on date D is the sum of MDEntrySize over its trade rows captured between 00:00 and
24:00 UTC of D (the same calendar-date cut the analysis uses). Only the `trade` arrays of the entry files are
read, so this is a few minutes even for the whole period. Saturdays are skipped; Sundays are listed (their
evening is the opening of the Monday session) but the decision is taken on weekdays only: the roll date is the
first weekday with next > front where the next two weekdays say the same.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import os
import sys
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # run from anywhere

from src.mdp3.extract import TRADE_COLS  # noqa: E402
from src.pipeline.run_all import _dates, trading_day_files  # noqa: E402

T = {c: i for i, c in enumerate(TRADE_COLS)}
DAY_NS = 86400 * 10 ** 9
_SIDS: tuple = ()


def _init(sids):
    global _SIDS
    _SIDS = sids


def _sums(args):
    """{sid: [volume, trades]} of one entry file, trades captured in [t0, t1) only."""
    path, t0, t1 = args
    with np.load(path) as z:
        tr = z["trade"]
    out = {s: [0, 0] for s in _SIDS}
    if len(tr):
        tr = tr[(tr[:, 0] >= t0) & (tr[:, 0] < t1)]
        for s in _SIDS:
            m = tr[:, T["sid"]] == s
            if m.any():
                out[s][0] = int(tr[m, T["size"]].sum())
                out[s][1] = int(m.sum())
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--entries", required=True)
    ap.add_argument("--root", required=True, help="pcap root; only used to list the files of the date")
    ap.add_argument("--dates", required=True, help="YYYYMMDD or YYYYMMDD-YYYYMMDD")
    ap.add_argument("--front", required=True, help="SYMBOL:SECURITYID")
    ap.add_argument("--next", required=True, help="SYMBOL:SECURITYID")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--out", help="write the daily volumes to this CSV")
    a = ap.parse_args(argv)

    front, f_sid = a.front.split(":")
    nxt, n_sid = a.next.split(":")
    sids = (int(f_sid), int(n_sid))
    rows = []
    with Pool(a.workers, initializer=_init, initargs=(sids,)) as pool:
        for d in _dates(a.dates):
            date = dt.date(int(d[:4]), int(d[4:6]), int(d[6:]))
            if date.weekday() == 5:
                continue                                    # Saturday: Globex is closed
            files, n_warm, _ = trading_day_files(a.root, a.entries, [d])
            t0 = int(dt.datetime(date.year, date.month, date.day, tzinfo=dt.timezone.utc).timestamp()) * 10 ** 9
            tot = {s: [0, 0] for s in sids}
            for part in pool.map(_sums, [(f, t0, t0 + DAY_NS) for f in files]):
                for s, (v, n) in part.items():
                    tot[s][0] += v
                    tot[s][1] += n
            rows.append(dict(date=d, weekday=date.strftime("%a"), files=len(files),
                             v_front=tot[sids[0]][0], t_front=tot[sids[0]][1],
                             v_next=tot[sids[1]][0], t_next=tot[sids[1]][1]))
            r = rows[-1]
            share = r["v_next"] / max(1, r["v_next"] + r["v_front"])
            print(f"{d} {r['weekday']}  {front} {r['v_front']:>12,} ({r['t_front']:>8,} trades)   {nxt} {r['v_next']:>12,} "
                  f"({r['t_next']:>8,} trades)   share of {nxt}: {share:6.1%}", flush=True)

    weekdays = [r for r in rows if dt.date(int(r["date"][:4]), int(r["date"][4:6]), int(r["date"][6:])).weekday() < 5]
    roll = None
    for i in range(len(weekdays) - 2):
        r0, r1, r2 = weekdays[i], weekdays[i + 1], weekdays[i + 2]
        if all(r["v_next"] > r["v_front"] for r in (r0, r1, r2)):
            roll = r0["date"]
            break
    print(f"\nRoll date ({nxt} trades more than {front} on the day and on the next two weekdays): "
          f"{roll if roll else 'not found in the range'}")
    if roll:
        i = next(k for k, r in enumerate(weekdays) if r["date"] == roll)
        print("around it (weekday, share of the volume traded in " + nxt + "): "
              + "  ".join(f"{r['date'][4:]} {r['v_next'] / max(1, r['v_next'] + r['v_front']):.0%}" for r in weekdays[max(0, i - 4):i + 5]))
    if a.out:
        with open(a.out, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        print(f"volumes written to {a.out}")
    return 0 if roll else 1


if __name__ == "__main__":
    sys.exit(main())
