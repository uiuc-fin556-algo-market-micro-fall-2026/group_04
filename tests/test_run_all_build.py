"""run_all build goes on with the next contract when one of them has no entries (an expired one).

Run: pytest tests/test_run_all_build.py -v

On 2026-12-06 the first period build stopped at ESH5 for every date after ESH5's expiry: build() raised
SystemExit, which cmd_build's `except Exception` does not catch, so ESM5 was never built for 2025-03-23..04-30
and the run reported 27 "failed" dates.
"""
import argparse

import numpy as np
import pytest

from src.mdp3 import extract as ex
from src.mdp3 import synth as S
from src.mdp3.schema import Action as A, EntryType as E
from src.pipeline import run_all
from src.pipeline.build_buckets import build

SID, PORT, K = 5002, 14310, 3
T0 = 1_738_656_000_000_000_000  # 2025-02-03 21:00:00 UTC
P = S.price


def _e(px, sz, rpt, lvl, act, et, n=1):
    return dict(px=P(px), size=sz, sid=SID, rpt_seq=rpt, n_orders=n, level=lvl, action=act, etype=et)


def _entries_and_pcap_placeholder(tmp_path):
    """One entry file of the evening before the date (the warm-up) and the pcap name it belongs to."""
    recs, state = [], {"rpt": 0, "seq": 0, "t": T0}

    def msg(specs):
        state["rpt"] += 1
        state["seq"] += 1
        state["t"] += 10 ** 7
        r, q, t = state["rpt"], state["seq"], state["t"]
        recs.append((t, S.udp_frame(S.mdp_packet(q, t, [S.t46(t, 0, [_e(*s[:2], r, *s[2:]) for s in specs])]), dport=PORT)))

    msg([(6000.00, 10, 1, A.NEW, E.BID, 3), (5999.75, 5, 2, A.NEW, E.BID, 1), (5999.50, 7, 3, A.NEW, E.BID, 2),
         (5999.25, 4, 4, A.NEW, E.BID, 1), (5999.00, 9, 5, A.NEW, E.BID, 4),
         (6000.25, 8, 1, A.NEW, E.OFFER, 2), (6000.50, 4, 2, A.NEW, E.OFFER, 1), (6000.75, 6, 3, A.NEW, E.OFFER, 3),
         (6010.00, 5, 4, A.NEW, E.OFFER, 1), (6010.25, 3, 5, A.NEW, E.OFFER, 1)])
    msg([(6000.00, 11, 1, A.CHANGE, E.BID, 3), (6000.25, 9, 1, A.CHANGE, E.OFFER, 2)])   # streaks 2 / 2
    msg([(6000.00, 12, 1, A.CHANGE, E.BID, 3), (6000.25, 7, 1, A.CHANGE, E.OFFER, 2)])   # 3 / 3: trusted here
    msg([(6000.00, 13, 1, A.CHANGE, E.BID, 3)])
    sc = ex.Scanner(sids=[SID], ports=[PORT])
    sc.scan_buffer(np.frombuffer(S.pcap_bytes(recs)[24:], dtype=np.uint8), True)
    res = sc.result()
    entries = tmp_path / "entries"
    entries.mkdir()
    np.savez(entries / "dc3-glbx-a-20250203T210000.npz", book=res.book, trade=res.trade, reset=res.reset,
             status=res.status, snap=res.snap, gap=res.gap)
    root = tmp_path / "root"
    (root / "20250203").mkdir(parents=True)
    (root / "20250203" / "dc3-glbx-a-20250203T210000.pcap.zst").touch()   # run_all build only lists the pcap names
    return root, entries


def test_a_contract_without_entries_does_not_stop_the_next_one(tmp_path, capsys):
    root, entries = _entries_and_pcap_placeholder(tmp_path)
    a = argparse.Namespace(root=str(root), entries=str(entries), dates="20250204", out=str(tmp_path / "buckets"),
                           contracts=["ESM5:4916:0.25", "ESH5:5002:0.25"], depth=5, bucket_min=5, min_coverage=0.5,
                           bootstrap="learn", learn_streak=K)
    rc = run_all.cmd_build(a)
    out = capsys.readouterr().out
    assert rc == 1 and "FAILED ESM5:4916:0.25: FileNotFoundError: no book entries for sid 4916" in out
    assert not (tmp_path / "buckets" / "ESM5_20250204_20250204.parquet").exists()
    assert (tmp_path / "buckets" / "ESH5_20250204_20250204.parquet").exists()
    assert '"events": 2' in out   # the third message is the first trusted one, the fourth the second


def test_build_without_entries_raises_an_ordinary_exception(tmp_path):
    with pytest.raises(FileNotFoundError):
        build([], 4916, "ESM5", 0.25, str(tmp_path / "x.parquet"), learn_streak=K)
