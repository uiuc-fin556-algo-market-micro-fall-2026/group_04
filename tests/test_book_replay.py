"""Book replay semantics: reset -> full re-send -> increments -> lost packet -> reset -> BookReset -> snapshot.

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
    # the marker-based rules, explicitly: learn is the default since this capture carries no marker (D15)
    rp = BookReplay(SID, depth_levels=5, port=PORT, bootstrap="reset").replay(
        res.book, res.trade, res.reset, res.status, res.snap, t_end=T0 + 10**9, gaps=res.gap)
    return res, rp


def _e(sid, px, sz, rpt, lvl, act, et, n=1):
    return dict(px=P(px) if px is not None else None, size=sz, sid=sid, rpt_seq=rpt, n_orders=n, level=lvl, action=act, etype=et)


def test_reset_gap_bookreset_snapshot():
    recs = []
    t = [T0 + i * 10**7 for i in range(14)]
    # cold start before any reset: partial levels only -> must NOT emit
    recs.append((t[0], S.udp_frame(S.mdp_packet(1, t[0], [S.t46(t[0], 0, [_e(SID, 6000.0, 10, 7, 1, A.CHANGE, E.BID)])]), dport=PORT)))
    recs.append((t[1], S.udp_frame(S.mdp_packet(2, t[1], [S.t4(t[1], 0x20, [310])]), dport=PORT)))
    # first message after reset = full re-send (recovery messages carry MatchEventIndicator bit 5)
    recs.append((t[2], S.udp_frame(S.mdp_packet(3, t[2], [S.t46(t[2], 0xA0, [
        _e(SID, 6000.00, 10, 1, 1, A.NEW, E.BID, 3), _e(SID, 6000.25, 8, 1, 1, A.NEW, E.OFFER, 2), _e(SID, 5999.75, 5, 1, 2, A.NEW, E.BID)])]), dport=PORT)))
    recs.append((t[3], S.udp_frame(S.mdp_packet(4, t[3], [S.t46(t[3], 0, [_e(SID, 6000.00, 12, 2, 1, A.CHANGE, E.BID, 4)])]), dport=PORT)))
    # implied entry is ignored for outright depth
    recs.append((t[4], S.udp_frame(S.mdp_packet(5, t[4], [S.t46(t[4], 0, [_e(SID, 6000.50, 99, 3, 1, A.NEW, E.IMPLIED_BID)])]), dport=PORT)))
    # packet 6 is lost (channel sequence 5 -> 7), taking the updates with RptSeq 4 and 5 with it
    recs.append((t[5], S.udp_frame(S.mdp_packet(7, t[5], [S.t46(t[5], 0, [_e(SID, 6000.00, 20, 6, 1, A.CHANGE, E.BID)])]), dport=PORT)))
    recs.append((t[6], S.udp_frame(S.mdp_packet(8, t[6], [S.t46(t[6], 0, [_e(SID, 6000.00, 21, 7, 1, A.CHANGE, E.BID)])]), dport=PORT)))
    # reset on a different channel does not touch us; ours does
    recs.append((t[7], S.udp_frame(S.mdp_packet(9, t[7], [S.t4(t[7], 0x20, [312])]), dport=PORT)))
    recs.append((t[8], S.udp_frame(S.mdp_packet(10, t[8], [S.t4(t[8], 0x20, [310])]), dport=PORT)))
    recs.append((t[9], S.udp_frame(S.mdp_packet(11, t[9], [S.t46(t[9], 0, [
        _e(SID, 6001.00, 5, 1, 1, A.NEW, E.BID), _e(SID, 6001.25, 3, 1, 1, A.NEW, E.OFFER)])]), dport=PORT)))
    recs.append((t[10], S.udp_frame(S.mdp_packet(12, t[10], [S.t46(t[10], 0, [_e(SID, 6001.00, 0, 2, 1, A.DELETE, E.BID, 0)])]), dport=PORT)))
    # BookReset 'J' + re-send in one message
    recs.append((t[11], S.udp_frame(S.mdp_packet(13, t[11], [S.t46(t[11], 0, [
        _e(SID, None, 0, 3, 0, A.NEW, E.BOOK_RESET, 0), _e(SID, 6000.50, 2, 3, 1, A.NEW, E.BID)])]), dport=PORT)))
    recs.append((t[12], S.udp_frame(S.mdp_packet(14, t[12], [S.t48(t[12], 0, [dict(px=P(6001.25), size=3, sid=SID, rpt_seq=4, n_orders=2, aggressor=1, entry_id=1)])]), dport=PORT)))
    recs.append((t[13], S.udp_frame(S.mdp_packet(15, t[13], [S.t30(t[13], SID, ST.HALT)]), dport=PORT)))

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
    assert rp.gaps == [(t[5], 6, 7)]  # the lost packet, as the scanner saw it: expected sequence 6, got 7
    assert ev[3][EV["bid_px"]] == P(6001.00) and ev[3][EV["ask_px"]] == P(6001.25) and ev[3][EV["depth_bid"]] == 5
    assert ev[4][EV["bid_px"]] == NULL64 and ev[4][EV["ask_px"]] == P(6001.25) and ev[4][EV["spread"]] == NULL64
    assert ev[5][EV["bid_px"]] == P(6000.50) and ev[5][EV["bid_sz"]] == 2 and ev[5][EV["ask_px"]] == NULL64
    assert rp.n_resets == 3 and rp.n_book_reset_entries == 1 and rp.n_level_mismatch == 0  # 312's reset is counted, not applied
    assert len(rp.trades) == 1 and rp.trades[0, 1] == P(6001.25) and rp.trades[0, 2] == 3
    assert list(rp.status[:, 1]) == [ST.HALT]
    # invalid intervals: cold start, "reset" (waiting for the re-send), the RptSeq gap, then "reset" again at t8
    assert [(a, b, r) for a, b, r in rp.invalid] == [(t[0], t[1], "cold"), (t[1], t[2], "reset"), (t[5], t[8], "gap"), (t[8], t[9], "reset")]
    assert abs(rp.coverage(t[0], t[13]) - (t[13] - t[0] - (t[2] - t[0]) - (t[9] - t[5])) / (t[13] - t[0])) < 1e-12


def test_rptseq_jump_without_a_lost_packet_is_not_a_gap():
    """The per-instrument RptSeq counts message types the entries do not hold (MBO, implied, statistics): on
    real data it jumps between consecutive book updates all the time. Only the channel's packet sequence can
    tell a loss, and the entries carry it as gap rows."""
    recs = []
    t = [T0 + i * 10**7 for i in range(6)]
    recs.append((t[0], S.udp_frame(S.mdp_packet(100, t[0], [S.t4(t[0], 0x20, [310])]), dport=PORT)))
    recs.append((t[1], S.udp_frame(S.mdp_packet(101, t[1], [S.t46(t[1], 0xA0, [
        _e(SID, 6000.00, 10, 7, 1, A.NEW, E.BID), _e(SID, 6000.25, 8, 7, 1, A.NEW, E.OFFER)])]), dport=PORT)))
    # every update is followed by a message of another template for the same instrument (not stored): RptSeq +2
    recs.append((t[2], S.udp_frame(S.mdp_packet(102, t[2], [S.t46(t[2], 0, [_e(SID, 6000.00, 12, 9, 1, A.CHANGE, E.BID)])]), dport=PORT)))
    recs.append((t[3], S.udp_frame(S.mdp_packet(103, t[3], [S.t48(t[3], 0, [dict(px=P(6000.25), size=3, sid=SID, rpt_seq=11, n_orders=2, aggressor=1, entry_id=1)])]), dport=PORT)))
    recs.append((t[4], S.udp_frame(S.mdp_packet(104, t[4], [S.t46(t[4], 0, [_e(SID, 6000.25, 5, 13, 1, A.CHANGE, E.OFFER)])]), dport=PORT)))
    res, rp = _run(recs)
    assert len(res.gap) == 0 and rp.gaps == [] and rp.n_dup_or_old == 0
    assert [int(x) for x in rp.events[:, EV["ts_ns"]]] == [t[1], t[2], t[4]]  # a trade is recorded, not emitted
    assert rp.events[-1][EV["ask_sz"]] == 5 and len(rp.trades) == 1 and rp.n_level_mismatch == 0


def test_channel_gap_is_ours_only_if_the_rptseq_breaks():
    """A lost packet on the channel that did not carry this instrument (its next update continues the RptSeq)
    leaves the book as it is; one that took an update with it is a gap."""
    recs = []
    t = [T0 + i * 10**7 for i in range(8)]
    recs.append((t[0], S.udp_frame(S.mdp_packet(100, t[0], [S.t4(t[0], 0x20, [310])]), dport=PORT)))
    recs.append((t[1], S.udp_frame(S.mdp_packet(101, t[1], [S.t46(t[1], 0xA0, [
        _e(SID, 6000.00, 10, 7, 1, A.NEW, E.BID), _e(SID, 6000.25, 8, 7, 1, A.NEW, E.OFFER)])]), dport=PORT)))
    recs.append((t[2], S.udp_frame(S.mdp_packet(103, t[2], [S.t46(t[2], 0, [_e(SID, 6000.00, 11, 8, 1, A.CHANGE, E.BID)])]), dport=PORT)))  # 102 lost, not ours
    recs.append((t[3], S.udp_frame(S.mdp_packet(104, t[3], [S.t46(t[3], 0, [_e(SID, 6000.00, 12, 9, 1, A.CHANGE, E.BID)])]), dport=PORT)))
    recs.append((t[4], S.udp_frame(S.mdp_packet(107, t[4], [S.t46(t[4], 0, [_e(SID, 6000.25, 6, 12, 1, A.CHANGE, E.OFFER)])]), dport=PORT)))  # 105, 106 lost with rpt 10, 11
    recs.append((t[5], S.udp_frame(S.mdp_packet(108, t[5], [S.t46(t[5], 0, [_e(SID, 6000.25, 5, 13, 1, A.CHANGE, E.OFFER)])]), dport=PORT)))
    recs.append((t[6], S.udp_frame(S.mdp_packet(110, t[6], [S.t46(t[6], 0, [_e(SID, 6000.25, 4, 14, 1, A.CHANGE, E.OFFER)])]), dport=PORT)))  # 109 lost, not ours
    res, rp = _run(recs)
    assert len(res.gap) == 3 and rp.n_gaps_not_ours == 2
    assert rp.gaps == [(t[4], 105, 107)]
    assert [int(x) for x in rp.events[:, EV["ts_ns"]]] == [t[1], t[2], t[3]]
    assert [(a, b, r) for a, b, r in rp.invalid] == [(t[0], t[1], "reset"), (t[4], T0 + 10**9, "gap")]


def test_messages_keep_their_wire_order_inside_a_packet():
    """Inside one packet the trade summary of an event comes before its book update and carries the smaller
    RptSeq. Sorting by timestamp (equal inside a packet) with the book first would flag the trade as out of
    order - 84,939 times on ESH5, 2025-02-04."""
    recs = []
    t = [T0 + i * 10**7 for i in range(4)]
    recs.append((t[0], S.udp_frame(S.mdp_packet(100, t[0], [S.t4(t[0], 0x20, [310])]), dport=PORT)))
    recs.append((t[1], S.udp_frame(S.mdp_packet(101, t[1], [S.t46(t[1], 0xA0, [
        _e(SID, 6000.00, 10, 7, 1, A.NEW, E.BID), _e(SID, 6000.25, 8, 7, 1, A.NEW, E.OFFER)])]), dport=PORT)))
    recs.append((t[2], S.udp_frame(S.mdp_packet(102, t[2], [
        S.t48(t[2], 0, [dict(px=P(6000.25), size=3, sid=SID, rpt_seq=8, n_orders=2, aggressor=1, entry_id=1)]),
        S.t46(t[2], 0, [_e(SID, 6000.25, 5, 9, 1, A.CHANGE, E.OFFER)])]), dport=PORT)))
    res, rp = _run(recs)
    assert len(res.book) == 3 and len(res.trade) == 1            # both messages of the third packet were decoded
    assert rp.n_dup_or_old == 0 and len(rp.trades) == 1 and rp.trades[0, 1] == P(6000.25) and rp.trades[0, 2] == 3
    assert [int(x) for x in rp.events[:, EV["ts_ns"]]] == [t[1], t[2]] and rp.events[-1][EV["ask_sz"]] == 5


def test_delete_thru_and_delete_from_take_the_price_in_the_entry():
    """FIX MDUpdateAction / CME MDP 3.0: Delete Thru removes levels 1 through the price in the entry (that
    level and every better one); Delete From removes that level and every worse one. The Dec-1 code had Thru
    the other way round and From without its own price; real ES data showed it on 2026-12-06."""
    recs = []
    t = [T0 + i * 10**7 for i in range(6)]
    recs.append((t[0], S.udp_frame(S.mdp_packet(1, t[0], [S.t4(t[0], 0x20, [310])]), dport=PORT)))
    recs.append((t[1], S.udp_frame(S.mdp_packet(2, t[1], [S.t46(t[1], 0xA0, [
        _e(SID, 6000.00, 10, 1, 1, A.NEW, E.BID, 3), _e(SID, 5999.75, 5, 1, 2, A.NEW, E.BID), _e(SID, 5999.50, 7, 1, 3, A.NEW, E.BID),
        _e(SID, 5999.25, 4, 1, 4, A.NEW, E.BID), _e(SID, 6000.25, 8, 1, 1, A.NEW, E.OFFER, 2), _e(SID, 6000.50, 4, 1, 2, A.NEW, E.OFFER),
        _e(SID, 6000.75, 6, 1, 3, A.NEW, E.OFFER), _e(SID, 6010.00, 5, 1, 4, A.NEW, E.OFFER)])]), dport=PORT)))
    # asks 6000.25 and 6000.50 are taken out: Delete Thru names the last of them
    recs.append((t[2], S.udp_frame(S.mdp_packet(3, t[2], [S.t46(t[2], 0, [_e(SID, 6000.50, 0, 2, 0, A.DELETE_THRU, E.OFFER)])]), dport=PORT)))
    # bids 5999.50 and 5999.25 go: Delete From names the first of them
    recs.append((t[3], S.udp_frame(S.mdp_packet(4, t[3], [S.t46(t[3], 0, [_e(SID, 5999.50, 0, 3, 0, A.DELETE_FROM, E.BID)])]), dport=PORT)))
    # the rest of the asks, from 6000.75 on
    recs.append((t[4], S.udp_frame(S.mdp_packet(5, t[4], [S.t46(t[4], 0, [_e(SID, 6000.75, 0, 4, 0, A.DELETE_FROM, E.OFFER)])]), dport=PORT)))
    res, rp = _run(recs)
    ev = rp.events
    assert [int(x) for x in ev[:, EV["ts_ns"]]] == [t[1], t[2], t[3], t[4]] and rp.n_level_mismatch == 0
    assert ev[1][EV["ask_px"]] == P(6000.75) and ev[1][EV["n_levels_ask"]] == 2 and ev[1][EV["bid_px"]] == P(6000.00)
    assert ev[2][EV["bid_px"]] == P(6000.00) and ev[2][EV["n_levels_bid"]] == 2 and ev[2][EV["depth_bid"]] == 15
    assert ev[3][EV["ask_px"]] == NULL64 and ev[3][EV["spread"]] == NULL64 and ev[3][EV["n_levels_ask"]] == 0


def test_levels_beyond_the_published_depth_are_dropped():
    """MBP10 says nothing about a level once it has fallen out of the ten best - not even when it is deleted. A
    book that keeps it holds a price the feed no longer knows (ESH5 2025-02-04: stale levels sat between a swept
    range and the levels the feed then announced as new). The replay keeps the ten best a side."""
    recs = []
    t = [T0 + i * 10**7 for i in range(6)]
    recs.append((t[0], S.udp_frame(S.mdp_packet(1, t[0], [S.t4(t[0], 0x20, [310])]), dport=PORT)))
    recs.append((t[1], S.udp_frame(S.mdp_packet(2, t[1], [S.t46(t[1], 0xA0, [
        _e(SID, 6000.25 + 0.25 * i, 5 + i, 1, i + 1, A.NEW, E.OFFER) for i in range(10)] + [_e(SID, 5999.75, 4, 1, 1, A.NEW, E.BID)])]), dport=PORT)))
    recs.append((t[2], S.udp_frame(S.mdp_packet(3, t[2], [S.t46(t[2], 0, [_e(SID, 6000.00, 3, 2, 1, A.NEW, E.OFFER)])]), dport=PORT)))   # pushes 6002.50 out
    recs.append((t[3], S.udp_frame(S.mdp_packet(4, t[3], [S.t46(t[3], 0, [_e(SID, 6000.00, 0, 3, 1, A.DELETE, E.OFFER)])]), dport=PORT)))   # nothing takes its place
    recs.append((t[4], S.udp_frame(S.mdp_packet(5, t[4], [S.t46(t[4], 0, [_e(SID, 6002.50, 9, 4, 10, A.NEW, E.OFFER)])]), dport=PORT)))    # back as level 10
    res, rp = _run(recs)
    ev = rp.events
    assert [int(e[EV["n_levels_ask"]]) for e in ev] == [10, 10, 9, 10] and rp.n_level_mismatch == 0
    assert ev[2][EV["ask_px"]] == P(6000.25) and ev[3][EV["ask_px"]] == P(6000.25)


def test_snapshot_recovers_after_gap_and_level_check():
    recs = []
    t = [T0 + i * 10**7 for i in range(6)]
    recs.append((t[0], S.udp_frame(S.mdp_packet(1, t[0], [S.t4(t[0], 0x20, [310])]), dport=PORT)))
    recs.append((t[1], S.udp_frame(S.mdp_packet(2, t[1], [S.t46(t[1], 0, [
        _e(SID, 6000.00, 10, 1, 1, A.NEW, E.BID), _e(SID, 6000.25, 8, 1, 1, A.NEW, E.OFFER)])]), dport=PORT)))
    recs.append((t[2], S.udp_frame(S.mdp_packet(4, t[2], [S.t46(t[2], 0, [_e(SID, 6000.00, 10, 3, 1, A.CHANGE, E.BID)])]), dport=PORT)))  # packet 3 lost: the update with rpt 2
    recs.append((t[3], S.udp_frame(S.mdp_packet(5, t[3], [S.t52(3, SID, 4, t[3], [
        dict(px=P(5999.75), size=4, n_orders=2, level=1, etype=E.BID), dict(px=P(6000.50), size=6, n_orders=1, level=1, etype=E.OFFER)])]), dport=PORT)))
    # wrong MDPriceLevel on purpose: our book says 6000.50 is level 1 but the entry claims 2 -> counted, not fatal
    recs.append((t[4], S.udp_frame(S.mdp_packet(6, t[4], [S.t46(t[4], 0, [_e(SID, 6000.50, 7, 6, 2, A.CHANGE, E.OFFER)])]), dport=PORT)))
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
    recs.append((t[1], S.udp_frame(S.mdp_packet(2, t[1], [S.t46(t[1], 0, [_e(SID, 6000.00, 10, 1, 1, A.NEW, E.BID)])]), dport=PORT)))
    recs.append((t[2], S.udp_frame(S.mdp_packet(3, t[2], [S.t46(t[2], 0, [_e(SID, 6000.00, 10, 1, 1, A.NEW, E.BID)])]), dport=PORT)))  # dup
    recs.append((t[3], S.udp_frame(S.mdp_packet(4, t[3], [S.t46(t[3], 0, [_e(SID, 6000.00, 11, 2, 1, A.CHANGE, E.BID)])]), dport=PORT)))
    res, rp = _run(recs)
    assert len(rp.events) == 2 and rp.n_dup_or_old == 1 and rp.gaps == []
