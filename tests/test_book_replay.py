"""Book replay semantics: reset -> full re-send -> increments -> RptSeq gap -> reset -> BookReset -> snapshot.

Run: pytest tests/test_book_replay.py -v
"""
import numpy as np

from src.mdp3 import extract as ex
from src.mdp3 import synth as S
from src.mdp3.book import EV, BookReplay
from src.mdp3.schema import Action as A, EntryType as E, NULL64, TradingStatus as ST

SID, PORT = 5002, 14310
T0 = 1_738_656_000_000_000_000
P = S.price


def _run(records, **kw):
    sc = ex.Scanner(sids=[SID], ports=[PORT])
    raw = S.pcap_bytes(records)
    # feed bytes directly through the scanner (same path as scan_file, minus the file)
    sc.scan_buffer(__import__("numpy").frombuffer(raw[24:], dtype=np.uint8), True)
    res = sc.result()
    rp = BookReplay(SID, depth_levels=5, port=PORT).replay(res.book, res.trade, res.reset, res.status, res.snap, t_end=T0 + 10**9)
    return res, rp


def _e(sid, px, sz, rpt, lvl, act, et, n=1):
    return dict(px=P(px) if px is not None else None, size=sz, sid=sid, rpt_seq=rpt, n_orders=n, level=lvl, action=act, etype=et)


def test_reset_gap_bookreset_snapshot():
    recs = []
    t = [T0 + i * 10**7 for i in range(14)]
    # cold start before any reset: partial levels only -> must NOT emit
    recs.append((t[0], S.udp_frame(S.mdp_packet(1, t[0], [S.t46(t[0], 0x80, [_e(SID, 6000.0, 10, 7, 1, A.CHANGE, E.BID)])]), dport=PORT)))
    recs.append((t[1], S.udp_frame(S.mdp_packet(2, t[1], [S.t4(t[1], 0x20, [310])]), dport=PORT)))
    # first message after reset = full re-send (recovery messages carry MatchEventIndicator bit 5)
    recs.append((t[2], S.udp_frame(S.mdp_packet(3, t[2], [S.t46(t[2], 0xA0, [
        _e(SID, 6000.00, 10, 1, 1, A.NEW, E.BID, 3), _e(SID, 6000.25, 8, 1, 1, A.NEW, E.OFFER, 2), _e(SID, 5999.75, 5, 1, 2, A.NEW, E.BID)])]), dport=PORT)))
    recs.append((t[3], S.udp_frame(S.mdp_packet(4, t[3], [S.t46(t[3], 0x80, [_e(SID, 6000.00, 12, 2, 1, A.CHANGE, E.BID, 4)])]), dport=PORT)))
    # implied entry is ignored for outright depth
    recs.append((t[4], S.udp_frame(S.mdp_packet(5, t[4], [S.t46(t[4], 0x80, [_e(SID, 6000.50, 99, 3, 1, A.NEW, E.IMPLIED_BID)])]), dport=PORT)))
    # RptSeq gap 4 -> 6
    recs.append((t[5], S.udp_frame(S.mdp_packet(6, t[5], [S.t46(t[5], 0x80, [_e(SID, 6000.00, 20, 6, 1, A.CHANGE, E.BID)])]), dport=PORT)))
    recs.append((t[6], S.udp_frame(S.mdp_packet(7, t[6], [S.t46(t[6], 0x80, [_e(SID, 6000.00, 21, 7, 1, A.CHANGE, E.BID)])]), dport=PORT)))
    # reset on a different channel does not touch us; ours does
    recs.append((t[7], S.udp_frame(S.mdp_packet(8, t[7], [S.t4(t[7], 0x20, [312])]), dport=PORT)))
    recs.append((t[8], S.udp_frame(S.mdp_packet(9, t[8], [S.t4(t[8], 0x20, [310])]), dport=PORT)))
    recs.append((t[9], S.udp_frame(S.mdp_packet(10, t[9], [S.t46(t[9], 0x80, [
        _e(SID, 6001.00, 5, 1, 1, A.NEW, E.BID), _e(SID, 6001.25, 3, 1, 1, A.NEW, E.OFFER)])]), dport=PORT)))
    recs.append((t[10], S.udp_frame(S.mdp_packet(11, t[10], [S.t46(t[10], 0x80, [_e(SID, 6001.00, 0, 2, 1, A.DELETE, E.BID, 0)])]), dport=PORT)))
    # BookReset 'J' + re-send in one message
    recs.append((t[11], S.udp_frame(S.mdp_packet(12, t[11], [S.t46(t[11], 0x80, [
        _e(SID, None, 0, 3, 0, A.NEW, E.BOOK_RESET, 0), _e(SID, 6000.50, 2, 3, 1, A.NEW, E.BID)])]), dport=PORT)))
    recs.append((t[12], S.udp_frame(S.mdp_packet(13, t[12], [S.t48(t[12], 0, [dict(px=P(6001.25), size=3, sid=SID, rpt_seq=4, n_orders=2, aggressor=1, entry_id=1)])]), dport=PORT)))
    recs.append((t[13], S.udp_frame(S.mdp_packet(14, t[13], [S.t30(t[13], SID, ST.HALT)]), dport=PORT)))

    res, rp = _run(recs)
    ev = rp.events
    # emissions: after reset (t2), change (t3), implied msg (t4), re-send (t9), delete (t10), book-reset msg (t11)
    assert len(ev) == 6, len(ev)
    assert list(ev[:, EV["ts_ns"]]) == [t[2], t[3], t[4], t[9], t[10], t[11]]
    e0 = ev[0]
    assert e0[EV["bid_px"]] == P(6000.00) and e0[EV["bid_sz"]] == 10 and e0[EV["bid_n"]] == 3
    assert e0[EV["ask_px"]] == P(6000.25) and e0[EV["ask_sz"]] == 8 and e0[EV["ask_n"]] == 2
    assert e0[EV["depth_bid"]] == 15 and e0[EV["depth_ask"]] == 8
    assert e0[EV["spread"]] == P(0.25) and e0[EV["mid"]] == P(6000.125)
    assert ev[1][EV["bid_sz"]] == 12
    assert ev[2][EV["depth_bid"]] == 17  # implied entry did not change outright depth (12 + 5 after the change)
    assert rp.n_implied_entries == 1
    assert rp.gaps == [(t[5], 4, 6)]  # last good rpt_seq was 3 (the implied message counts too)
    assert ev[3][EV["bid_px"]] == P(6001.00) and ev[3][EV["ask_px"]] == P(6001.25) and ev[3][EV["depth_bid"]] == 5
    assert ev[4][EV["bid_px"]] == NULL64 and ev[4][EV["ask_px"]] == P(6001.25) and ev[4][EV["spread"]] == NULL64
    assert ev[5][EV["bid_px"]] == P(6000.50) and ev[5][EV["bid_sz"]] == 2 and ev[5][EV["ask_px"]] == NULL64
    assert rp.n_resets == 3 and rp.n_book_reset_entries == 1 and rp.n_level_mismatch == 0  # 312's reset is counted, not applied
    assert len(rp.trades) == 1 and rp.trades[0, 1] == P(6001.25) and rp.trades[0, 2] == 3
    assert list(rp.status[:, 1]) == [ST.HALT]
    # invalid intervals: cold start, "reset" (waiting for the re-send), the RptSeq gap, then "reset" again at t8
    assert [(a, b, r) for a, b, r in rp.invalid] == [(t[0], t[1], "cold"), (t[1], t[2], "reset"), (t[5], t[8], "gap"), (t[8], t[9], "reset")]
    assert abs(rp.coverage(t[0], t[13]) - (t[13] - t[0] - (t[2] - t[0]) - (t[9] - t[5])) / (t[13] - t[0])) < 1e-12


def test_snapshot_recovers_after_gap_and_level_check():
    recs = []
    t = [T0 + i * 10**7 for i in range(6)]
    recs.append((t[0], S.udp_frame(S.mdp_packet(1, t[0], [S.t4(t[0], 0x20, [310])]), dport=PORT)))
    recs.append((t[1], S.udp_frame(S.mdp_packet(2, t[1], [S.t46(t[1], 0x80, [
        _e(SID, 6000.00, 10, 1, 1, A.NEW, E.BID), _e(SID, 6000.25, 8, 1, 1, A.NEW, E.OFFER)])]), dport=PORT)))
    recs.append((t[2], S.udp_frame(S.mdp_packet(3, t[2], [S.t46(t[2], 0x80, [_e(SID, 6000.00, 10, 9, 1, A.CHANGE, E.BID)])]), dport=PORT)))  # gap
    recs.append((t[3], S.udp_frame(S.mdp_packet(4, t[3], [S.t52(3, SID, 10, t[3], [
        dict(px=P(5999.75), size=4, n_orders=2, level=1, etype=E.BID), dict(px=P(6000.50), size=6, n_orders=1, level=1, etype=E.OFFER)])]), dport=PORT)))
    # wrong MDPriceLevel on purpose: our book says 6000.50 is level 1 but the entry claims 2 -> counted, not fatal
    recs.append((t[4], S.udp_frame(S.mdp_packet(5, t[4], [S.t46(t[4], 0x80, [_e(SID, 6000.50, 7, 11, 2, A.CHANGE, E.OFFER)])]), dport=PORT)))
    res, rp = _run(recs)
    ev = rp.events
    assert len(ev) == 3 and list(ev[:, EV["ts_ns"]]) == [t[1], t[3], t[4]]
    assert ev[1][EV["bid_px"]] == P(5999.75) and ev[1][EV["ask_px"]] == P(6000.50) and ev[1][EV["spread"]] == P(0.75)
    assert rp.n_snapshots == 1 and rp.n_level_mismatch == 1 and len(rp.gaps) == 1
    assert [(a, b, r) for a, b, r in rp.invalid] == [(t[0], t[1], "reset"), (t[2], t[3], "gap")]


def test_duplicate_rpt_is_ignored_not_fatal():
    recs = []
    t = [T0 + i * 10**7 for i in range(4)]
    recs.append((t[0], S.udp_frame(S.mdp_packet(1, t[0], [S.t4(t[0], 0x20, [310])]), dport=PORT)))
    recs.append((t[1], S.udp_frame(S.mdp_packet(2, t[1], [S.t46(t[1], 0x80, [_e(SID, 6000.00, 10, 1, 1, A.NEW, E.BID)])]), dport=PORT)))
    recs.append((t[2], S.udp_frame(S.mdp_packet(3, t[2], [S.t46(t[2], 0x80, [_e(SID, 6000.00, 10, 1, 1, A.NEW, E.BID)])]), dport=PORT)))  # dup
    recs.append((t[3], S.udp_frame(S.mdp_packet(4, t[3], [S.t46(t[3], 0x80, [_e(SID, 6000.00, 11, 2, 1, A.CHANGE, E.BID)])]), dport=PORT)))
    res, rp = _run(recs)
    assert len(rp.events) == 2 and rp.n_dup_or_old == 1 and rp.gaps == []


def test_end_of_event_groups_trade_and_book_without_transient_returns():
    from src.mdp3.metrics import bucket_metrics

    t = [T0 + i * 10**7 for i in range(5)]
    initial = S.t46(t[1], 0xA0, [
        _e(SID, 6000, 10, 1, 1, A.NEW, E.BID),
        _e(SID, 6000.25, 8, 1, 1, A.NEW, E.OFFER),
    ])
    trade = S.t48(t[2], 1, [dict(px=P(6000), size=10, sid=SID, rpt_seq=2,
                                 n_orders=1, aggressor=2, entry_id=1)])
    transient = S.t46(t[2], 0x04, [
        _e(SID, 6000, 0, 3, 1, A.DELETE, E.BID),
        _e(SID, 5999, 5, 3, 1, A.NEW, E.BID),
    ])
    final = S.t46(t[2], 0x84, [_e(SID, 6000, 7, 4, 1, A.NEW, E.BID)])
    unfinished = S.t46(t[4], 0, [_e(SID, 6000, 1, 5, 1, A.CHANGE, E.BID)])
    packets = [[S.t4(t[0], 0x20, [310])], [initial], [trade, transient], [final], [unfinished]]
    _, replay = _run([(ts, S.udp_frame(S.mdp_packet(i + 1, ts, msgs), dport=PORT))
                      for i, (ts, msgs) in enumerate(zip(t, packets))])
    assert not replay.gaps
    assert replay.events[:, EV["ts_ns"]].tolist() == [t[1], t[3]]
    assert replay.events[:, EV["bid_sz"]].tolist() == [10, 7]
    assert replay.events[-1, EV["depth_bid"]] == 12
    bucket = bucket_metrics(replay, T0, T0 + 300 * 10**9).iloc[0]
    assert bucket.rv_bp == 0 and bucket.spread_ticks == 1 and bucket.volume == 10


def test_trade_end_flag_finishes_pending_book_once_and_pre_open_is_not_trading():
    t = [T0 + i * 10**7 for i in range(6)]
    packets = [
        [S.t4(t[0], 0x20, [310])],
        [S.t30(t[1], SID, ST.PRE_OPEN)],
        [S.t46(t[2], 0x20, [_e(SID, 6000, 10, 1, 1, A.NEW, E.BID)]),
         S.t48(t[2], 0x81, [dict(px=P(6000), size=1, sid=SID, rpt_seq=2)])],
        [S.t30(t[3], SID, ST.READY)],
        [S.t48(t[4], 0x81, [dict(px=P(6000), size=1, sid=SID, rpt_seq=3)])],
        [S.t46(t[5], 0x80, [_e(SID, 6000, 8, 4, 1, A.CHANGE, E.BID)])],
    ]
    _, replay = _run([(ts, S.udp_frame(S.mdp_packet(i + 1, ts, msgs), dport=PORT))
                      for i, (ts, msgs) in enumerate(zip(t, packets))])
    assert not replay.gaps
    assert replay.events[:, EV["ts_ns"]].tolist() == [t[2], t[5]]
    assert replay.events[:, EV["trading"]].tolist() == [0, 1]
    assert replay.events[:, EV["match_event"]].tolist() == [0x81, 0x80]
