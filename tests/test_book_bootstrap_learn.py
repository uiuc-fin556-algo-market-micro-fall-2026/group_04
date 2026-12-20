"""Learn-mode bootstrap (BookReplay, the default since 2026-12-06): for captures that carry no reset markers.

Run: pytest tests/test_book_bootstrap_learn.py -v

A stream without ChannelReset4, a 'J' entry or a snapshot leaves the marker-based ("reset") replay cold for
ever. In learn mode the book starts empty at the first update and is trusted once, on each side, every one of
the depth levels has been confirmed since the book last lost trust and the last K level-carrying messages
agreed with the feed's own MDPriceLevel. Loss of trust comes from a level that disagrees, a crossed book, or a
lost packet that took one of our updates with it - not from RptSeq jumps, which real data shows between most
consecutive updates (other message types share the number). docs/decisions.md D15.
"""
import numpy as np
import pandas as pd

from src.mdp3 import extract as ex
from src.mdp3 import synth as S
from src.mdp3.book import EV, BookReplay
from src.mdp3.schema import Action as A, EntryType as E

SID, PORT = 5002, 14310
T0 = 1_738_656_000_000_000_000
P = S.price
K = 3

BIDS = [(6000.00, 10, 1, A.NEW, E.BID, 3), (5999.75, 5, 2, A.NEW, E.BID, 1), (5999.50, 7, 3, A.NEW, E.BID, 2),
        (5999.25, 4, 4, A.NEW, E.BID, 1), (5999.00, 9, 5, A.NEW, E.BID, 4)]
ASKS = [(6000.25, 8, 1, A.NEW, E.OFFER, 2), (6000.50, 4, 2, A.NEW, E.OFFER, 1), (6000.75, 6, 3, A.NEW, E.OFFER, 3),
        (6010.00, 5, 4, A.NEW, E.OFFER, 1), (6010.25, 3, 5, A.NEW, E.OFFER, 1)]


def _e(px, sz, rpt, lvl, act, et, n=1):
    return dict(px=P(px) if px is not None else None, size=sz, sid=SID, rpt_seq=rpt, n_orders=n, level=lvl,
                action=act, etype=et)


def _stream(bad=False, lost=None, rpt_skip=1, n_extra=2, top_only=False):
    """Five levels a side built from scratch, then touches whose level numbers are right. Specs are
    (px, size, level, action, side, n_orders). `top_only`: only level 1 is ever built and touched, so the
    deeper levels are never confirmed. `bad`: a Delete that claims level 2 for our level 3. `lost`: one packet
    of the channel goes missing before the last messages - "other": it was another instrument's (our RptSeq
    continues), "ours": it carried our next update. `rpt_skip`: RptSeq numbers consumed between two of our
    updates by messages that are not stored (MBO, implied, statistics). Returns (records, ts)."""
    recs, ts, state = [], {}, {"rpt": 0, "seq": 0, "t": T0}

    def msg(specs):
        state["rpt"] += rpt_skip
        state["seq"] += 1
        state["t"] += 10 ** 7
        r, q, t = state["rpt"], state["seq"], state["t"]
        recs.append((t, S.udp_frame(S.mdp_packet(q, t, [S.t46(t, 0, [_e(*s[:2], r, *s[2:]) for s in specs])]), dport=PORT)))
        return t

    ts["init"] = msg((BIDS[:1] + ASKS[:1]) if top_only else (BIDS + ASKS))                      # streaks 1 / 1
    ts["a"] = msg([(6000.00, 11, 1, A.CHANGE, E.BID, 3), (6000.25, 9, 1, A.CHANGE, E.OFFER, 2)])  # 2 / 2
    ts["b"] = msg([(6000.00, 12, 1, A.CHANGE, E.BID, 3), (6000.25, 7, 1, A.CHANGE, E.OFFER, 2)])  # 3 / 3: trusted here
    ts["c"] = msg([(6000.00, 13, 1, A.CHANGE, E.BID, 3)])                                          # bid only: stays trusted
    if bad:
        ts["bad"] = msg([(5999.50, 5, 2, A.DELETE, E.BID, 1)])       # our level 3, the feed says 2: bid streak 0
        ts["r1"] = msg([(6000.00, 14, 1, A.CHANGE, E.BID, 3), (5999.75, 6, 2, A.CHANGE, E.BID, 1)])
        ts["r2"] = msg([(5999.50, 8, 3, A.CHANGE, E.BID, 2), (5999.00, 10, 5, A.CHANGE, E.BID, 4)])
        ts["r3"] = msg([(5999.25, 4, 4, A.CHANGE, E.BID, 1), (6000.25, 6, 1, A.CHANGE, E.OFFER, 2)])  # every level again: trusted
    if lost:
        state["seq"] += 1                      # one packet of the channel never arrives
        if lost == "ours":
            state["rpt"] += rpt_skip            # ... and it carried our next update
        ts["gap"] = msg([(6000.00, 17, 1, A.CHANGE, E.BID, 3)])
    for i in range(n_extra):
        msg([(6000.00, 20 + i, 1, A.CHANGE, E.BID, 3)])
    return recs, ts


def _scan(records):
    sc = ex.Scanner(sids=[SID], ports=[PORT])
    raw = S.pcap_bytes(records)
    sc.scan_buffer(np.frombuffer(raw[24:], dtype=np.uint8), True)
    return sc.result()


def _replay(records, **kw):
    res = _scan(records)
    rp = BookReplay(SID, depth_levels=5, port=PORT, **kw).replay(
        res.book, res.trade, res.reset, res.status, res.snap, t_end=T0 + 10 ** 9, gaps=res.gap)
    return rp, res


def test_learn_keeps_only_the_published_depth():
    """The book keeps the `book_levels` best prices a side. A level that falls out is dropped - the feed stops
    maintaining it - and is back only when the feed announces it again."""
    recs, state = [], {"rpt": 0, "t": T0}

    def msg(specs):
        state["rpt"] += 1
        state["t"] += 10 ** 7
        r, q, t = state["rpt"], state["rpt"], state["t"]
        recs.append((t, S.udp_frame(S.mdp_packet(q, t, [S.t46(t, 0, [_e(*s[:2], r, *s[2:]) for s in specs])]), dport=PORT)))

    msg([(6000.00, 10, 1, A.NEW, E.BID, 3), (6000.25, 8, 1, A.NEW, E.OFFER, 2)])
    msg([(5999.75, 5, 2, A.NEW, E.BID, 1)])
    msg([(5999.50, 7, 3, A.NEW, E.BID, 2)])      # accepted at level 3, then dropped: only the two best are kept
    res = _scan(recs)
    rp = BookReplay(SID, depth_levels=1, port=PORT, bootstrap="learn", learn_streak=1, book_levels=2).replay(
        res.book, res.trade, res.reset, res.status, res.snap, t_end=T0 + 10 ** 9, gaps=res.gap)
    assert [int(e[EV["n_levels_bid"]]) for e in rp.events] == [1, 2, 2] and rp.n_learn_mismatch == 0
    assert rp.events[-1][EV["bid_px"]] == P(6000.00) and rp.events[-1][EV["depth_bid"]] == 10   # depth over the one level asked for


def test_learn_is_the_default():
    """Adopted for this capture on 2026-12-06 (D15): it carries no reset marker, so the marker-based rules
    never make a book trusted."""
    recs, ts = _stream()
    rp, _ = _replay(recs)                                     # no bootstrap argument
    assert rp.bootstrap == "learn" and rp.learn_streak == 100 and len(rp.events) == 0   # K = 100 is more messages than the stream has
    rp, _ = _replay(recs, learn_streak=K)
    assert [int(e[0]) for e in rp.events] == [ts["b"], ts["c"], T0 + 5 * 10 ** 7, T0 + 6 * 10 ** 7]
    reset, _ = _replay(recs, bootstrap="reset")
    assert reset.bootstrap == "reset" and len(reset.events) == 0
    assert len(reset.invalid) == 1 and reset.invalid[0][2] == "cold" and reset.invalid[0][1] == T0 + 10 ** 9
    with np.testing.assert_raises(ValueError):
        BookReplay(SID, bootstrap="guess")


def test_learn_trusts_after_streak_on_each_side():
    recs, ts = _stream()
    rp, _ = _replay(recs, bootstrap="learn", learn_streak=K)
    # init and a are below the streak; b reaches it and is the first emission
    assert [int(e[0]) for e in rp.events] == [ts["b"], ts["c"], T0 + 5 * 10 ** 7, T0 + 6 * 10 ** 7]
    assert rp.first_trusted_ts == ts["b"]
    assert [(a, b) for a, b, _ in rp.invalid] == [(ts["init"], ts["b"])]
    assert rp.n_learn_mismatch == 0 and rp.n_learn_untrust == 0 and rp.n_learn_crossed == 0
    assert rp.n_learn_checks == 10 + 2 + 2 + 1 + 2 and rp.summary()["bootstrap"] == "learn"
    ev = rp.events[-1]
    assert ev[4] == P(6000.00) and ev[6] == 3 and ev[7] == P(6000.25) and ev[14] == P(6000.125)


def test_learn_needs_every_level_confirmed_on_each_side():
    """Touches of level 1 alone do not make a book trusted whose deeper levels were never seen."""
    recs, ts = _stream(top_only=True, n_extra=5)
    rp, _ = _replay(recs, bootstrap="learn", learn_streak=1)
    assert len(rp.events) == 0 and rp.n_learn_mismatch == 0 and rp.n_learn_crossed == 0
    assert rp.invalid == [(ts["init"], T0 + 10 ** 9, "cold")]
    assert [(a, b) for a, b, _ in rp.invalid_for_streak(1)] == [(ts["init"], T0 + 10 ** 9)]


def test_learn_loses_trust_on_a_level_that_disagrees():
    log = []
    recs, ts = _stream(bad=True)
    rp, _ = _replay(recs, bootstrap="learn", learn_streak=K, disagree_log=log, max_disagree=1)
    assert [int(e[0]) for e in rp.events] == [ts["b"], ts["c"], ts["r3"], T0 + 9 * 10 ** 7, T0 + 10 * 10 ** 7]
    assert [(a, b, r) for a, b, r in rp.invalid] == [(ts["init"], ts["b"], "cold"), (ts["bad"], ts["r3"], "learn")]
    assert rp.n_learn_mismatch == 1 and rp.n_learn_untrust == 1
    # what disagreed: a Delete claiming level 2 for a price that is our level 3; one example kept, with the
    # last messages of that side up to and including the disagreeing one
    assert rp.learn_mismatch_by == {(True, A.DELETE, 2, 3): 1}
    assert len(log) == 1 and log[0]["ts"] == ts["bad"] and log[0]["entries"] == [(True, A.DELETE, 2, P(5999.50), 3, 5)]
    assert log[0]["book"][0][0][0] == P(6000.00) and len(log[0]["book"][1]) == 5
    assert list(log[0]["before"]) == ["bid"] and log[0]["before"]["bid"][-1][0] == ts["bad"]
    assert log[0]["before"]["bid"][-1][2][0][0] == A.DELETE
    # the other thresholds from the same trail: the streak is not what matters here, the re-confirmation is
    assert [(a, b) for a, b, _ in rp.invalid_for_streak(1)] == [(ts["bad"], ts["r3"])]
    assert [(a, b) for a, b, _ in rp.invalid_for_streak(K)] == [(a, b) for a, b, _ in rp.invalid]
    assert [(a, b) for a, b, _ in rp.invalid_for_streak(100)] == [(ts["init"], T0 + 10 ** 9)]


def test_learn_rptseq_jumps_are_not_losses():
    """Other message types of the instrument (MBO, implied, statistics) consume RptSeq numbers that the
    entries do not hold: the number jumps between every pair of our updates."""
    recs, ts = _stream(rpt_skip=2)
    rp, _ = _replay(recs, bootstrap="learn", learn_streak=K)
    assert [int(e[0]) for e in rp.events] == [ts["b"], ts["c"], T0 + 5 * 10 ** 7, T0 + 6 * 10 ** 7]
    assert rp.gaps == [] and rp.n_learn_untrust == 0 and len(rp.invalid) == 1


def test_learn_ignores_a_lost_packet_that_was_not_ours():
    """The instrument's next update continues its RptSeq, so the lost packets did not carry one of its updates."""
    recs, ts = _stream(lost="other", rpt_skip=1)
    rp, res = _replay(recs, bootstrap="learn", learn_streak=K)
    assert len(res.gap) == 1 and res.gap[0, 1] == PORT          # the scanner saw the channel gap
    assert rp.gaps == [] and rp.n_gaps_not_ours == 1 and rp.n_learn_untrust == 0
    assert [int(e[0]) for e in rp.events] == [ts["b"], ts["c"], ts["gap"], T0 + 6 * 10 ** 7, T0 + 7 * 10 ** 7]


def test_learn_treats_a_lost_packet_before_a_rptseq_jump_as_a_loss():
    """Known limit: when other message types sit between our updates, a channel gap followed by a jump of the
    usual size cannot be told from a lost update of ours (a lost size change leaves no trace in the level
    numbers either way), so it counts as a loss and the book is re-learned."""
    recs, ts = _stream(lost="other", rpt_skip=2)
    rp, _ = _replay(recs, bootstrap="learn", learn_streak=K)
    assert rp.gaps == [(ts["gap"], 5, 6)] and rp.n_gaps_not_ours == 0 and rp.n_learn_untrust == 1
    assert [int(e[0]) for e in rp.events] == [ts["b"], ts["c"]]


def test_learn_loses_trust_when_a_lost_packet_took_our_update():
    recs, ts = _stream(lost="ours", rpt_skip=2)
    rp, res = _replay(recs, bootstrap="learn", learn_streak=K)
    assert len(res.gap) == 1 and rp.gaps == [(ts["gap"], 5, 6)] and rp.n_gaps_not_ours == 0
    assert [r for _, _, r in rp.invalid] == ["cold", "gap"]
    assert [(a, b, r) for a, b, r in rp.invalid][1] == (ts["gap"], T0 + 10 ** 9, "gap")
    assert rp.n_learn_untrust == 1
    # after the gap both streaks and both sets of confirmed levels start over; the extra messages only touch level 1
    assert [int(e[0]) for e in rp.events] == [ts["b"], ts["c"]]


def test_learn_does_not_trust_a_crossed_book():
    recs, ts = _stream(n_extra=1)
    state = {"rpt": 5, "seq": 5, "t": T0 + 5 * 10 ** 7}
    for px, sz, lvl, act, et in [(6000.50, 5, 1, A.NEW, E.BID), (6000.00, 6, 2, A.CHANGE, E.BID)]:   # level numbers agree
        state["rpt"] += 1
        state["seq"] += 1
        state["t"] += 10 ** 7
        r, q, t = state["rpt"], state["seq"], state["t"]
        recs.append((t, S.udp_frame(S.mdp_packet(q, t, [S.t46(t, 0, [_e(px, sz, r, lvl, act, et)])]), dport=PORT)))
        ts[px] = t
    rp, _ = _replay(recs, bootstrap="learn", learn_streak=K)
    assert [int(e[0]) for e in rp.events] == [ts["b"], ts["c"], T0 + 5 * 10 ** 7]   # nothing once the book is crossed
    assert [(a, b, r) for a, b, r in rp.invalid][1:] == [(ts[6000.50], T0 + 10 ** 9, "learn")]
    assert rp.n_learn_crossed == 2 and rp.n_learn_mismatch == 0     # crossed is not a level disagreement


def test_a_result_survives_a_later_use_of_the_replay_object():
    """Events are kept in one flat buffer that the result shares (no copy); once a result exists the replay
    appends to a new buffer, so the result cannot change under its user's feet."""
    recs, _ = _stream()
    res = _scan(recs)
    br = BookReplay(SID, depth_levels=5, port=PORT, bootstrap="learn", learn_streak=K)
    first = br.replay(res.book, res.trade, res.reset, res.status, res.snap, t_end=T0 + 10 ** 9, gaps=res.gap)
    snapshot = first.events.copy()
    assert first.events.shape == (4, len(EV)) and first.events.dtype == np.int64
    assert first.events.nbytes == 4 * len(EV) * 8          # 16 int64 a row, nothing else held per event
    br.replay(res.book, res.trade, res.reset, res.status, res.snap, t_end=T0 + 10 ** 9, gaps=res.gap)
    assert np.array_equal(first.events, snapshot) and first.summary()["events"] == 4


def test_build_passes_the_mode_through(tmp_path):
    from src.pipeline.build_buckets import build

    recs, _ = _stream()
    res = _scan(recs)
    f = tmp_path / "dc3-glbx-a-20250203T150000.npz"
    np.savez(f, book=res.book, trade=res.trade, reset=res.reset, status=res.status, snap=res.snap, gap=res.gap)
    cold = build([str(f)], SID, "ESH5", 0.25, str(tmp_path / "reset.parquet"), bootstrap="reset")
    warm = build([str(f)], SID, "ESH5", 0.25, str(tmp_path / "learn.parquet"), learn_streak=K)   # learn is the default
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
    # depth 1: the other instrument only ever shows its best level
    mine = build([str(f)], SID, "ESH5", 0.25, str(tmp_path / "a.parquet"), depth=1, bootstrap="learn", learn_streak=K)
    other = build([str(f)], OTHER, "ESM5", 0.25, str(tmp_path / "b.parquet"), depth=1, bootstrap="learn", learn_streak=K)
    assert mine["events"] == 4 and mine["trades"] == 0 and mine["security_id"] == SID
    assert other["events"] == 2 and other["trades"] == 1 and other["security_id"] == OTHER


def test_two_files_with_clashing_message_ids_are_two_messages(tmp_path):
    """Message ids restart at 0 in every entry file; a file holding one message and the next file's first
    message then share id 0 and must not be replayed as one."""
    from src.pipeline.build_buckets import load_entries

    res = _scan(_stream()[0])
    first = res.book[res.book[:, 1] == 0]                          # 10 entries: the first message
    np.savez(tmp_path / "a.npz", book=first, trade=res.trade, reset=res.reset, status=res.status, snap=res.snap, gap=res.gap)
    np.savez(tmp_path / "b.npz", book=res.book, trade=res.trade, reset=res.reset, status=res.status, snap=res.snap, gap=res.gap)
    ents = load_entries([str(tmp_path / "a.npz"), str(tmp_path / "b.npz")])
    assert len(ents["book"]) == len(first) + len(res.book)
    assert (ents["book"][:, 1] >> 32).tolist() == [0] * len(first) + [1] * len(res.book)
    assert len(np.unique(ents["book"][:, 1])) == 1 + int(res.book[-1, 1]) + 1
