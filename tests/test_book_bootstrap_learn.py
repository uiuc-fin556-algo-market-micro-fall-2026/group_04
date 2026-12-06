"""Learn-mode bootstrap (BookReplay(bootstrap="learn")): for captures that carry no reset markers.

Run: pytest tests/test_book_bootstrap_learn.py -v

A stream without ChannelReset4, a 'J' entry or a snapshot leaves the default ("reset") replay cold for
ever. In learn mode the book starts empty at the first update and is trusted once, on each side, the last K
level-carrying messages agreed with the feed's own MDPriceLevel. Open design decision: docs/decisions.md D15.
"""
import numpy as np
import pandas as pd

from src.mdp3 import extract as ex
from src.mdp3 import synth as S
from src.mdp3.book import BookReplay
from src.mdp3.schema import Action as A, EntryType as E

SID, PORT = 5002, 14310
T0 = 1_738_656_000_000_000_000
P = S.price
K = 3


def _e(px, sz, rpt, lvl, act, et, n=1):
    return dict(px=P(px) if px is not None else None, size=sz, sid=SID, rpt_seq=rpt, n_orders=n, level=lvl,
                action=act, etype=et)


def _stream(bad=False, gap=False, n_extra=2):
    """Bids 6000.00 / 5999.75, asks 6000.25 / 6000.50 built from scratch, then touches whose level numbers are
    right. `bad`: a Delete of a level we never saw. `gap`: one RptSeq number skipped. Returns (records, ts)."""
    recs, ts, state = [], {}, {"rpt": 0, "t": T0}

    def msg(specs):
        state["rpt"] += 1
        state["t"] += 10 ** 7
        r, t = state["rpt"], state["t"]
        recs.append((t, S.udp_frame(S.mdp_packet(r, t, [S.t46(t, 0, [_e(*s[:2], r, *s[2:]) for s in specs])]), dport=PORT)))
        return t

    ts["init"] = msg([(6000.00, 10, 1, A.NEW, E.BID, 3), (5999.75, 5, 2, A.NEW, E.BID, 1),
                      (6000.25, 8, 1, A.NEW, E.OFFER, 2), (6000.50, 4, 2, A.NEW, E.OFFER, 1)])   # streaks 1 / 1
    ts["a"] = msg([(6000.00, 11, 1, A.CHANGE, E.BID, 3), (6000.25, 9, 1, A.CHANGE, E.OFFER, 2)])  # 2 / 2
    ts["b"] = msg([(6000.00, 12, 1, A.CHANGE, E.BID, 3), (6000.25, 7, 1, A.CHANGE, E.OFFER, 2)])  # 3 / 3: trusted here
    ts["c"] = msg([(6000.00, 13, 1, A.CHANGE, E.BID, 3)])                                          # bid only: stays trusted
    if bad:
        ts["bad"] = msg([(5999.50, 5, 2, A.DELETE, E.BID, 1)])                                      # never seen: bid streak 0
        ts["r1"] = msg([(6000.00, 14, 1, A.CHANGE, E.BID, 3), (6000.25, 6, 1, A.CHANGE, E.OFFER, 2)])
        ts["r2"] = msg([(6000.00, 15, 1, A.CHANGE, E.BID, 3), (6000.25, 5, 1, A.CHANGE, E.OFFER, 2)])
        ts["r3"] = msg([(6000.00, 16, 1, A.CHANGE, E.BID, 3), (6000.25, 4, 1, A.CHANGE, E.OFFER, 2)])  # trusted again
    if gap:
        state["rpt"] += 1                                                                         # one RptSeq is missing
        ts["gap"] = msg([(6000.00, 17, 1, A.CHANGE, E.BID, 3)])
    for i in range(n_extra):
        msg([(6000.00, 20 + i, 1, A.CHANGE, E.BID, 3)])
    return recs, ts


def _replay(records, **kw):
    sc = ex.Scanner(sids=[SID], ports=[PORT])
    raw = S.pcap_bytes(records)
    sc.scan_buffer(np.frombuffer(raw[24:], dtype=np.uint8), True)
    res = sc.result()
    return BookReplay(SID, depth_levels=5, port=PORT, **kw).replay(
        res.book, res.trade, res.reset, res.status, res.snap, t_end=T0 + 10 ** 9), res


def test_default_mode_stays_cold_without_markers():
    rp, _ = _replay(_stream()[0])
    assert rp.bootstrap == "reset" and len(rp.events) == 0
    assert len(rp.invalid) == 1 and rp.invalid[0][2] == "cold" and rp.invalid[0][1] == T0 + 10 ** 9
    with np.testing.assert_raises(ValueError):
        BookReplay(SID, bootstrap="guess")


def test_learn_trusts_after_streak_on_each_side():
    recs, ts = _stream()
    rp, _ = _replay(recs, bootstrap="learn", learn_streak=K)
    # init and a are below the streak; b re-establishes nothing but reaches it and is the first emission
    assert [int(e[0]) for e in rp.events] == [ts["b"], ts["c"], T0 + 5 * 10 ** 7, T0 + 6 * 10 ** 7]
    assert rp.first_trusted_ts == ts["b"]
    assert [(a, b) for a, b, _ in rp.invalid] == [(ts["init"], ts["b"])]
    assert rp.n_learn_mismatch == 0 and rp.n_learn_untrust == 0
    assert rp.n_learn_checks == 4 + 2 + 2 + 1 + 2 and rp.summary()["bootstrap"] == "learn"
    ev = rp.events[-1]
    assert ev[4] == P(6000.00) and ev[6] == 3 and ev[7] == P(6000.25) and ev[14] == P(6000.125)


def test_learn_loses_trust_on_a_level_we_never_saw():
    recs, ts = _stream(bad=True)
    rp, _ = _replay(recs, bootstrap="learn", learn_streak=K)
    assert [int(e[0]) for e in rp.events] == [ts["b"], ts["c"], ts["r3"], T0 + 9 * 10 ** 7, T0 + 10 * 10 ** 7]
    assert [(a, b, r) for a, b, r in rp.invalid] == [(ts["init"], ts["b"], "cold"), (ts["bad"], ts["r3"], "learn")]
    assert rp.n_learn_mismatch == 1 and rp.n_learn_untrust == 1
    # the other thresholds from the same trail: one agreeing bid message is enough at 1, never at 100
    assert [(a, b) for a, b, _ in rp.invalid_for_streak(1)] == [(ts["bad"], ts["r1"])]
    assert [(a, b) for a, b, _ in rp.invalid_for_streak(K)] == [(a, b) for a, b, _ in rp.invalid]
    assert [(a, b) for a, b, _ in rp.invalid_for_streak(100)] == [(ts["init"], T0 + 10 ** 9)]


def test_learn_loses_trust_on_a_rptseq_gap():
    recs, ts = _stream(gap=True)
    rp, _ = _replay(recs, bootstrap="learn", learn_streak=K)
    assert len(rp.gaps) == 1
    assert [r for _, _, r in rp.invalid] == ["cold", "gap"]
    assert rp.n_learn_untrust == 1
    # after the gap both streaks start over: the two extra messages bring the bid streak to 3, the ask to 0
    assert [int(e[0]) for e in rp.events] == [ts["b"], ts["c"]]


def test_build_passes_the_mode_through(tmp_path):
    from src.pipeline.build_buckets import build

    recs, _ = _stream()
    sc = ex.Scanner(sids=[SID], ports=[PORT])
    sc.scan_buffer(np.frombuffer(S.pcap_bytes(recs)[24:], dtype=np.uint8), True)
    res = sc.result()
    f = tmp_path / "dc3-glbx-a-20250203T150000.npz"
    np.savez(f, book=res.book, trade=res.trade, reset=res.reset, status=res.status, snap=res.snap, gap=res.gap)
    cold = build([str(f)], SID, "ESH5", 0.25, str(tmp_path / "reset.parquet"), bootstrap="reset")
    warm = build([str(f)], SID, "ESH5", 0.25, str(tmp_path / "learn.parquet"), bootstrap="learn", learn_streak=K)
    assert cold["events"] == 0 and cold["bootstrap"] == "reset"
    assert warm["events"] == 4 and warm["bootstrap"] == "learn" and warm["first_trusted_ts"] == T0 + 3 * 10 ** 7
    # reset mode: the cold interval opens at the first message, so the bucket's first 10 ms count as covered
    assert pd.read_parquet(tmp_path / "reset.parquet")["coverage"].max() < 1e-4
    assert pd.read_parquet(tmp_path / "learn.parquet")["coverage"].max() > 0.5


def test_build_keeps_only_its_own_security_id(tmp_path):
    """extract --sids a b puts both instruments' rows into one entries directory; a build for one of them
    must not see the other's quotes or trades. (2026-12-05: an ESM5 build reproduced ESH5's whole day.)"""
    from src.pipeline.build_buckets import build

    OTHER, PORT2 = 4916, 14318
    items = []
    for i, specs in enumerate([
        [(6100.00, 5, 1, A.NEW, E.BID), (6100.25, 6, 1, A.NEW, E.OFFER)],
        [(6100.00, 7, 1, A.CHANGE, E.BID), (6100.25, 6, 1, A.CHANGE, E.OFFER)],
        [(6100.00, 8, 1, A.CHANGE, E.BID), (6100.25, 5, 1, A.CHANGE, E.OFFER)],
        [(6100.00, 9, 1, A.CHANGE, E.BID)],
    ], 1):
        t = T0 + i * 10 ** 7 + 5 * 10 ** 6
        entries = [dict(px=P(px), size=sz, sid=OTHER, rpt_seq=i, n_orders=1, level=lvl, action=act, etype=et)
                   for px, sz, lvl, act, et in specs]
        items.append((t, S.udp_frame(S.mdp_packet(i, t, [S.t46(t, 0, entries)]), dport=PORT2)))
    t = T0 + 4 * 10 ** 7 + 6 * 10 ** 6
    items.append((t, S.udp_frame(S.mdp_packet(5, t, [S.t48(t, 0, [dict(px=P(6100.25), size=3, sid=OTHER, rpt_seq=5,
                                                                          n_orders=2, aggressor=1, entry_id=1)])]), dport=PORT2)))
    sc = ex.Scanner(sids=[SID, OTHER], ports=[PORT, PORT2])
    sc.scan_buffer(np.frombuffer(S.pcap_bytes(_stream()[0] + items)[24:], dtype=np.uint8), True)
    res = sc.result()
    f = tmp_path / "dc3-glbx-a-20250203T150000.npz"
    np.savez(f, book=res.book, trade=res.trade, reset=res.reset, status=res.status, snap=res.snap, gap=res.gap)
    mine = build([str(f)], SID, "ESH5", 0.25, str(tmp_path / "a.parquet"), bootstrap="learn", learn_streak=K)
    other = build([str(f)], OTHER, "ESM5", 0.25, str(tmp_path / "b.parquet"), bootstrap="learn", learn_streak=K)
    assert mine["events"] == 4 and mine["trades"] == 0 and mine["security_id"] == SID
    assert other["events"] == 2 and other["trades"] == 1 and other["security_id"] == OTHER
