"""MBP book replay for one SecurityID from the compact entry arrays produced by extract.py.

Rules implemented (CME MDP 3.0 – Market by Price, schema v13):
  * Book levels are kept as *sorted price -> (size, n_orders)* maps per side; MDPriceLevel is used only
    as a consistency check, because after a Delete the levels below shift up (and after a New they shift
    down) without being re-sent. MBP10 means depth beyond 10 levels is invisible: stated as a limitation.
  * MDEntryType '0' Bid / '1' Offer are outright liquidity; 'E'/'F' are implied and are ignored for the
    liquidity metrics; 'J' (BookReset) empties both sides for that instrument. MDUpdateAction Delete Thru
    removes levels 1 through the price in the entry (it and every better one), Delete From removes that
    level and every worse one.
  * RptSeq is per instrument and counts every message type of the instrument on its channel (MBP, MBO,
    implied, statistics, trades); the entries hold only some of them. So RptSeq recognises duplicates and
    out-of-order updates, and a jump on its own is not a loss. Packet loss is detected on the channel's packet
    sequence numbers by extract.py (GAP_COLS rows) and handed to `replay(gaps=...)`: a channel gap on our
    port is a loss only if the instrument's next update does not continue its RptSeq. A loss marks the book
    invalid until the next ChannelReset4 (daily, at session start), BookReset entry or SnapshotFullRefresh52
    (in learn mode: until the book has been re-learned). Nothing is emitted while invalid; the invalid
    intervals are reported as coverage.
  * ChannelReset4 carries ApplID = channel id; we match it against the UDP port (14000 + channel) the
    instrument's own updates arrived on. After the reset the first T46 for the instrument is a full
    re-send (New entries for every level), so it is applied as a fresh book.
Rules implemented (CME MDP 3.0 – Market by Price, schema v13):
  * bootstrap="learn" is the default (docs/decisions.md D15, adopted 2026-12-06 after validation on real days):
    the book starts empty at the first captured update, every entry is applied, and the book is trusted once
    every level on each side has been confirmed since the book last lost trust and the feed's own MDPriceLevel
    has agreed with the reconstructed rank for `learn_streak` consecutive messages on each side. This capture
    carries no ChannelReset4, no 'J' entry and no snapshot, so the markers below never make a book trusted.
  * bootstrap="reset" is for captures that do carry those markers.
  * Messages are replayed in capture order, which is the wire order (inside a packet the trade summary of
    an event comes before its book update); capture timestamps cannot give that order.
  * SecurityStatus30 (halt / close / ready) is carried on every event as `trading` so halted periods
    can be excluded from liquidity statistics.

Everything here is pure Python + numpy (dict ops per entry). It only ever sees the target instrument's
entries (extract.py filtered them), so it is cheap relative to parsing.
"""
from __future__ import annotations

from array import array
from collections import deque
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from .extract import BOOK_COLS, GAP_COLS, RESET_COLS, SNAP_COLS, STATUS_COLS, TRADE_COLS
from .schema import EntryType, NULL32, NULL64, PRICE_SCALE, TradingStatus

B = {c: i for i, c in enumerate(BOOK_COLS)}
T = {c: i for i, c in enumerate(TRADE_COLS)}
R = {c: i for i, c in enumerate(RESET_COLS)}
S = {c: i for i, c in enumerate(STATUS_COLS)}
P = {c: i for i, c in enumerate(SNAP_COLS)}
G = {c: i for i, c in enumerate(GAP_COLS)}

NEW, CHANGE, DELETE, DELETE_THRU, DELETE_FROM, OVERLAY = 0, 1, 2, 3, 4, 5
EV_COLS = ["ts_ns", "transact_time", "match_event", "trading", "bid_px", "bid_sz", "bid_n", "ask_px", "ask_sz", "ask_n",
           "depth_bid", "depth_ask", "n_levels_bid", "n_levels_ask", "mid", "spread"]
EV = {c: i for i, c in enumerate(EV_COLS)}


@dataclass
class ReplayResult:
    sid: int
    events: np.ndarray  # (n, 16) int64, prices as PRICE9 mantissas; NaN-equivalent = NULL64 when a side is empty
    trades: np.ndarray  # (m, 4) ts_ns, px_mantissa, size, aggressor
    status: np.ndarray  # (k, 2) ts_ns, status
    gaps: List[Tuple[int, int, int]]  # (ts_ns, expected_packet_seq, got_packet_seq): channel gaps that cost this instrument an update
    invalid: List[Tuple[int, int, str]]  # (from_ts, to_ts, reason); open-ended -> to_ts = -1
    n_book_msgs: int = 0
    n_entries: int = 0
    n_level_mismatch: int = 0
    n_implied_entries: int = 0
    n_dup_or_old: int = 0
    n_resets: int = 0
    n_snapshots: int = 0
    n_book_reset_entries: int = 0
    depth_levels: int = 5
    bootstrap: str = "reset"
    learn_streak: int = 0
    n_learn_checks: int = 0    # learn mode: level-carrying entries whose MDPriceLevel was checked against the book
    n_learn_mismatch: int = 0  # learn mode: messages whose level check failed
    n_learn_untrust: int = 0   # learn mode: times a trusted book lost trust (packet loss, level mismatch, crossed book)
    first_trusted_ts: int = -1
    n_learn_crossed: int = 0   # learn mode: messages after which the reconstructed book was crossed
    learn_mismatch_by: dict = field(default_factory=dict)  # learn mode: (is_bid, action, level, our_rank) -> entries
    n_gaps_not_ours: int = 0   # channel gaps after which the instrument's RptSeq continued: nothing of it was lost
    trail_ts: array = field(default_factory=lambda: array("q"))   # learn mode trail: after every message that carried a
    trail_sb: array = field(default_factory=lambda: array("q"))   # check: (ts, streak_bid, streak_ask, levels confirmed
    trail_sa: array = field(default_factory=lambda: array("q"))   # on the bid side, on the ask side) as bit masks
    trail_mb: array = field(default_factory=lambda: array("q"))
    trail_ma: array = field(default_factory=lambda: array("q"))
    t_first: int = -1
    t_end: int = -1
    entry_counts: dict = field(default_factory=dict)   # (entry type, action) -> entries seen, all message types
    after_batch: dict = field(default_factory=dict)    # (action, agreed) -> level checks right after a Delete Thru / From

    def invalid_for_streak(self, learn_streak: int) -> List[Tuple[int, int, str]]:
        """learn mode: the invalid intervals another threshold would have produced, from the recorded trail
        (the book is trusted wherever both streaks are >= the threshold and every level of both sides has been
        confirmed since the last reset). Without a trail: the intervals themselves."""
        k = max(1, int(learn_streak))
        if not self.trail_ts or self.bootstrap != "learn":
            return list(self.invalid)
        full = (1 << self.depth_levels) - 1
        out: List[Tuple[int, int, str]] = []
        start = self.t_first if self.t_first >= 0 else 0
        for ts, sb, sa, mb, ma in zip(self.trail_ts, self.trail_sb, self.trail_sa, self.trail_mb, self.trail_ma):
            ok = min(sb, sa) >= k and mb == full and ma == full
            if ok and start is not None:
                if ts > start:
                    out.append((start, ts, "learn"))
                start = None
            elif not ok and start is None:
                start = ts
        if start is not None:
            out.append((start, self.t_end, "learn"))
        return out

    def coverage(self, t0: int, t1: int) -> float:
        """Fraction of [t0, t1) during which the book was valid."""
        if t1 <= t0:
            return 0.0
        valid = 0
        for a, b, _ in self.invalid:
            a = max(a, t0)
            b = t1 if b < 0 else min(b, t1)
            if b > a:
                valid += b - a
        return 1.0 - valid / (t1 - t0)

    def summary(self) -> dict:
        return dict(sid=self.sid, events=len(self.events), trades=len(self.trades), gaps=len(self.gaps),
                    invalid_intervals=len(self.invalid), book_msgs=self.n_book_msgs, entries=self.n_entries,
                    level_mismatch=self.n_level_mismatch, implied=self.n_implied_entries,
                    dup_or_old=self.n_dup_or_old, resets=self.n_resets, snapshots=self.n_snapshots,
                    book_reset_entries=self.n_book_reset_entries, bootstrap=self.bootstrap,
                    learn_streak=self.learn_streak, learn_checks=self.n_learn_checks,
                    learn_mismatch=self.n_learn_mismatch, learn_untrust=self.n_learn_untrust,
                    learn_crossed=self.n_learn_crossed, gaps_not_ours=self.n_gaps_not_ours,
                    first_trusted_ts=self.first_trusted_ts)


class _Book:
    __slots__ = ("bids", "asks")

    def __init__(self):
        self.bids: Dict[int, Tuple[int, int]] = {}
        self.asks: Dict[int, Tuple[int, int]] = {}

    def clear(self):
        self.bids.clear()
        self.asks.clear()

    def top(self, side: Dict[int, Tuple[int, int]], n: int, best: str):
        """(best_px, best_sz, best_n, cum_depth_n, n_levels, [(px, sz) ...] first n levels)"""
        if not side:
            return NULL64, 0, 0, 0, 0, []
        keys = sorted(side, reverse=(best == "bid"))
        px0 = keys[0]
        sz, no = side[px0]
        cum = 0
        lv = []
        for k in keys[:n]:
            s, _ = side[k]
            cum += s
            lv.append((k, s))
        return px0, sz, (0 if no == NULL32 else no), cum, len(keys), lv


class BookReplay:
    def __init__(self, sid: int, depth_levels: int = 5, port: Optional[int] = None,
                 bootstrap: str = "learn", learn_streak: int = 100,
                 disagree_log: Optional[list] = None, max_disagree: int = 50, book_levels: int = 10):
        """bootstrap = "learn" (the default since 2026-12-06, docs/decisions.md D15): for captures that carry no
        reset marker - this one does not - the book starts empty at the first captured update, every entry is
        applied, and the book is trusted once, on *each* side, every one of the `depth_levels` levels has been
        confirmed by an agreeing check since the book last lost trust and the last `learn_streak` level-carrying
        messages in a row agreed with the feed's own MDPriceLevel (a resting order we never saw makes the feed's
        level number disagree with ours). A packet loss, a crossed book or a disagreeing message drops trust and
        the book re-learns.
        bootstrap = "reset": the book is trusted only after a ChannelReset4 re-send, a 'J' entry or a snapshot
        (the protocol's own markers) - for captures that carry them.

        disagree_log: a list; in learn mode the first `max_disagree` messages whose level check failed are
        appended to it with the book as it stood afterwards (diagnostics for real data, not for builds).

        book_levels: levels kept on each side of the book. The feed is MBP10: a level that falls out of the ten
        best is no longer maintained by the feed (not even its deletion is published), so it is dropped."""
        if bootstrap not in ("reset", "learn"):
            raise ValueError(f"unknown bootstrap mode: {bootstrap!r}")
        self.sid = int(sid)
        self.depth_levels = int(depth_levels)
        self.book_levels = max(1, int(book_levels))
        self.port = port  # UDP port (channel) this instrument is expected on; learned from its entries if None
        self.bootstrap = bootstrap
        self.learn_streak = max(1, int(learn_streak))
        self.book = _Book()
        self.valid = False
        self.reason = "cold"
        self.last_rpt: Optional[int] = None
        self.invalid_from: int = -1
        self.trading = True
        self.n_level_mismatch = 0
        self.n_implied = 0
        self.n_dup_old = 0
        self.n_entries = 0
        self.n_msgs = 0
        self.n_resets = 0
        self.n_snapshots = 0
        self.n_book_reset = 0
        self.gaps: List[Tuple[int, int, int]] = []
        self.invalid: List[Tuple[int, int, str]] = []
        # 16 values per event (EV_COLS) in one flat buffer: about 130 bytes an event. A list of Python lists
        # took about 700, and a busy day has 9-16 M events (the lab VM ran out of memory on 2026-12-06 with
        # sixteen such builds in parallel).
        self.events = array("q")
        # learn mode: per-side streak of agreeing level-carrying messages, and the trail of those streaks
        # (ts, streak_bid, streak_ask) so that other thresholds can be evaluated without a second replay
        self.streak_bid = 0
        self.streak_ask = 0
        self.full_levels = (1 << self.depth_levels) - 1
        # learn mode: levels 1..depth confirmed by an agreeing check on each side since its last reset (bit i = level i+1)
        self.mask_bid = 0
        self.mask_ask = 0
        self.trail_ts, self.trail_sb, self.trail_sa = array("q"), array("q"), array("q")
        self.trail_mb, self.trail_ma = array("q"), array("q")
        self.n_learn_checks = 0
        self.n_learn_mismatch = 0
        self.n_learn_untrust = 0
        self.first_trusted_ts: Optional[int] = None
        self.t_first: Optional[int] = None
        self.t_end: Optional[int] = None
        self.pending_batch = [0, 0]       # action of the last Delete Thru / From on each side, waiting for a level check
        self.after_batch: Dict[Tuple[int, bool], int] = {}
        self.side_log = (deque(maxlen=14), deque(maxlen=14)) if disagree_log is not None else None  # bids, asks
        self.last_seen: Optional[Dict[Tuple[bool, int], Tuple[int, int, int]]] = {} if disagree_log is not None else None
        self.n_learn_crossed = 0
        self.mismatch_by: Dict[Tuple[bool, int, int, int], int] = {}
        self.disagree_log = disagree_log
        self.max_disagree = max(0, int(max_disagree))
        # channel gaps seen since the instrument's last update; decided when the next update arrives
        self.pending_gaps: List[Tuple[int, int, int]] = []
        self.n_gaps_not_ours = 0

    # ---- helpers ---------------------------------------------------------------
    def _invalidate(self, ts: int, reason: str):
        if self.valid:
            self.invalid.append((ts, -1, reason))
        else:
            if self.invalid and self.invalid[-1][1] < 0:
                if self.invalid[-1][2] == reason:
                    self.reason = reason
                    return
                a = self.invalid[-1][0]
                self.invalid[-1] = (a, ts, self.invalid[-1][2])
            self.invalid.append((ts, -1, reason))
        self.valid = False
        self.reason = reason
        self.invalid_from = ts

    def _revalidate(self, ts: int):
        if self.invalid and self.invalid[-1][1] < 0:
            a, _, r = self.invalid[-1]
            self.invalid[-1] = (a, ts, r)
        self.valid = True
        self.reason = "ok"

    def _dup_or_old(self, rpt: int) -> bool:
        """A repeated or out-of-order update of the instrument (its RptSeq is not above the last one seen).
        An upward jump is *not* a loss: the per-instrument RptSeq also counts the message types the entries
        do not hold (MBO, implied, statistics). Loss is decided in _resolve_pending from the channel's packet
        sequence gaps."""
        if self.last_rpt is not None and rpt <= self.last_rpt \
                and not (self.last_rpt > 0xFFFF0000 and rpt < 0x10000):
            self.n_dup_old += 1
            return True
        return False

    def _resolve_pending(self, rpt: int) -> Optional[int]:
        """Call with the RptSeq of the instrument's next update after channel gaps were seen on its port.
        Returns the time of the first gap if that update does not continue the RptSeq (the lost packets took
        an update of this instrument with them), else None (the gaps were not ours)."""
        if not self.pending_gaps:
            return None
        first = self.pending_gaps[0][0]
        if ((rpt - self.last_rpt) & 0xFFFFFFFF) != 1:
            self.gaps.extend(self.pending_gaps)
            lost = True
        else:
            self.n_gaps_not_ours += len(self.pending_gaps)
            lost = False
        self.pending_gaps = []
        return first if lost else None

    def on_channel_gap(self, ts: int, port: int, expected: int, got: int):
        """The channel's packet sequence jumped between two captured packets (extract.py, GAP_COLS). Only a
        gap on our own port, after an update of the instrument was seen, can matter; whether it does is
        decided when the next update arrives (_resolve_pending)."""
        if port == self.port and self.last_rpt is not None:
            self.pending_gaps.append((ts, expected, got))

    def _lost_updates(self, ts: int):
        """The instrument lost updates. reset mode: wait for the next marker. learn mode: keep the book, but
        start both streaks over - a level that was never seen will show in the next checks."""
        if self.bootstrap == "learn":
            self._learn_reset(ts)
        if self.valid:
            self._invalidate(ts, "gap")
            if self.bootstrap == "learn":
                self.n_learn_untrust += 1

    def _apply_entry(self, px: int, size: int, n_orders: int, action: int, etype: int) -> bool:
        if etype == EntryType.BOOK_RESET:
            self.book.clear()
            self.n_book_reset += 1
            return True
        if etype in (EntryType.IMPLIED_BID, EntryType.IMPLIED_OFFER):
            self.n_implied += 1
            return False  # implied liquidity is tracked separately from outright depth
        if px == NULL64 and action != DELETE:
            return False
        side = self.book.bids if etype == EntryType.BID else self.book.asks
        if action == NEW:
            side[px] = (size, n_orders)
        elif action == CHANGE:
            side[px] = (size, n_orders)
        elif action == DELETE:
            side.pop(px, None)
        elif action == DELETE_THRU:  # levels 1 through the one in the message: this price and every better one
            gone = (lambda k: k >= px) if etype == EntryType.BID else (lambda k: k <= px)
            for k in [k for k in side if gone(k)]:
                del side[k]
        elif action == DELETE_FROM:  # from the level in the message to the worst: this price and every worse one
            gone = (lambda k: k <= px) if etype == EntryType.BID else (lambda k: k >= px)
            for k in [k for k in side if gone(k)]:
                del side[k]
        elif action == OVERLAY:
            self.n_dup_old += 1  # not used by futures outright books
        return True

    def _check_levels(self, rows: np.ndarray):
        for r in rows:
            et, act, lvl, px = int(r[B["etype"]]), int(r[B["action"]]), int(r[B["level"]]), int(r[B["px"]])
            if act not in (NEW, CHANGE) or et not in (EntryType.BID, EntryType.OFFER):
                continue
            side = self.book.bids if et == EntryType.BID else self.book.asks
            keys = sorted(side, reverse=(et == EntryType.BID))
            if px not in side or keys.index(px) + 1 != lvl:
                self.n_level_mismatch += 1

    def _emit(self, ts: int, transact: int, mei: int):
        n = self.depth_levels
        bpx, bsz, bn, bdepth, blv, _ = self.book.top(self.book.bids, n, "bid")
        apx, asz, an, adepth, alv, _ = self.book.top(self.book.asks, n, "ask")
        if bpx != NULL64 and apx != NULL64:
            mid = (bpx + apx) // 2
            spread = apx - bpx
        elif bpx != NULL64:
            mid, spread = bpx, NULL64
        elif apx != NULL64:
            mid, spread = apx, NULL64
        else:
            mid, spread = NULL64, NULL64
        self.events.extend((ts, transact, mei, 1 if self.trading else 0, bpx, bsz, bn, apx, asz, an,
                            bdepth, adepth, blv, alv, mid, spread))

    # ---- event handlers ----------------------------------------------------------
    def on_reset(self, ts: int, port: int, appl_id: int):
        """ChannelReset4 for channel `appl_id`; we own channel = our UDP port - 14000 (learned from entries)."""
        self.n_resets += 1
        if self.port is None or appl_id == self.port - 14000 or (appl_id == 0 and port == self.port):
            self.book.clear()
            self.last_rpt = None
            self._invalidate(ts, "reset")
            self._learn_reset(ts)

    def on_trade(self, ts: int, rpt: int) -> bool:
        """Trade summaries carry the same per-instrument RptSeq as book updates: advance it, ignore
        duplicates. Returns whether the book was trusted when the trade arrived (it is recorded either way)."""
        if self._dup_or_old(rpt):
            return False
        gap_ts = self._resolve_pending(rpt)
        self.last_rpt = rpt
        if gap_ts is not None:
            self._lost_updates(gap_ts)
        return self.valid

    def on_status(self, ts: int, status: int):
        if status in (TradingStatus.HALT, TradingStatus.CLOSE, TradingStatus.NOT_AVAILABLE, TradingStatus.POST_CLOSE):
            self.trading = False
        elif status in (TradingStatus.READY, TradingStatus.PRE_OPEN, TradingStatus.PRE_CROSS, TradingStatus.CROSS):
            self.trading = True

    def on_snapshot(self, ts: int, transact: int, rpt_seq: int, rows: np.ndarray):
        self.n_snapshots += 1
        self.book.clear()
        self._learn_reset(ts)
        for r in rows:
            self._apply_entry(int(r[P["px"]]), int(r[P["size"]]), int(r[P["n_orders"]]), NEW, int(r[P["etype"]]))
        self._trim()
        self.last_rpt = rpt_seq
        self._revalidate(ts)
        self._emit(ts, transact, 0)

    def on_book_message(self, ts: int, transact: int, mei: int, rows: np.ndarray):
        """rows: all entries of one T46 message for this sid, in wire order."""
        self.n_msgs += 1
        self.n_entries += len(rows)
        rpt = int(rows[0, B["rpt_seq"]])
        if self.port is None:
            self.port = int(rows[0, B["port"]])
        if self._dup_or_old(rpt):
            return  # duplicate or out-of-order instrument update
        gap_ts = self._resolve_pending(rpt)
        self.last_rpt = rpt
        if gap_ts is not None:
            self._lost_updates(gap_ts)
        if not self.valid:
            has_reset_entry = bool(np.any(rows[:, B["etype"]] == EntryType.BOOK_RESET))
            if has_reset_entry:
                # CME empties and re-sends the book in one message: trust it as a fresh start
                for r in rows:
                    self._apply_entry(int(r[B["px"]]), int(r[B["size"]]), int(r[B["n_orders"]]), int(r[B["action"]]), int(r[B["etype"]]))
                self._revalidate(ts)
            elif self.reason == "reset":
                # first message after a channel reset is a full re-send (New entries for every level)
                for r in rows:
                    self._apply_entry(int(r[B["px"]]), int(r[B["size"]]), int(r[B["n_orders"]]), int(r[B["action"]]), int(r[B["etype"]]))
                self._revalidate(ts)
            else:
                return  # cold start or after a gap: wait for reset / snapshot / book-reset
        else:
            for r in rows:
                self._apply_entry(int(r[B["px"]]), int(r[B["size"]]), int(r[B["n_orders"]]), int(r[B["action"]]), int(r[B["etype"]]))
        self._trim()
        self._check_levels(rows)
        self._emit(ts, transact, mei)

    # ---- learn mode: captures that carry no reset markers ---------------------------
    def _learn_reset(self, ts: int):
        """learn mode: the book was cleared, an update was lost or a level disagreed, so both streaks and both
        sets of confirmed levels start over."""
        self.streak_bid = self.streak_ask = 0
        self.mask_bid = self.mask_ask = 0
        self.pending_batch = [0, 0]
        for a, v in ((self.trail_ts, ts), (self.trail_sb, 0), (self.trail_sa, 0), (self.trail_mb, 0), (self.trail_ma, 0)):
            a.append(v)

    def _rank(self, side: Dict[int, Tuple[int, int]], px: int, is_bid: bool) -> int:
        """1-based position of px on its side in the reconstructed book (0 if px is not there)."""
        if px not in side:
            return 0
        return 1 + sum(1 for k in side if (k > px if is_bid else k < px))

    def _trim(self):
        """Keep only the best `book_levels` prices a side. MBP10 publishes ten levels and says nothing about a
        level once it has fallen out of that window - not even when it is deleted - so keeping it would keep a
        price the feed no longer knows. A level that still exists is announced as New level 10 when it returns."""
        n = self.book_levels
        for side, best_is_high in ((self.book.bids, True), (self.book.asks, False)):
            if len(side) > n:
                keep = set(sorted(side, reverse=best_is_high)[:n])
                for k in [k for k in side if k not in keep]:
                    del side[k]

    def _top_snapshot(self, n: int = 6) -> Tuple[list, list]:
        """(bids, asks) as [(px, size, n_orders), ...] best first, at most n levels a side (diagnostics)."""
        b = sorted(self.book.bids, reverse=True)[:n]
        a = sorted(self.book.asks)[:n]
        return [(px,) + self.book.bids[px] for px in b], [(px,) + self.book.asks[px] for px in a]

    def on_book_message_learn(self, ts: int, transact: int, mei: int, rows: np.ndarray):
        """learn mode: apply every entry; for each outright New / Change / Delete within `depth_levels`
        compare the feed's MDPriceLevel with the rank of that price in the reconstructed book (a Delete is
        checked before it is applied); then decide whether the book is trusted."""
        self.n_msgs += 1
        self.n_entries += len(rows)
        rpt = int(rows[0, B["rpt_seq"]])
        if self.port is None:
            self.port = int(rows[0, B["port"]])
        if self.t_first is None:
            self.t_first = ts
        if self._dup_or_old(rpt):
            return  # duplicate or out-of-order instrument update
        gap_ts = self._resolve_pending(rpt)
        self.last_rpt = rpt
        if gap_ts is not None:
            self._lost_updates(gap_ts)
        ok_bid, ok_ask = True, True
        bad_bid = bad_ask = False
        cleared = False
        checked: List[Tuple[bool, int, int, int, int, int]] = []  # (is_bid, action, level, px, our_rank, size)
        mb = ma = 0  # levels this message found where the feed says they are (bit i = level i + 1)
        side_rows = ([], []) if self.side_log is not None else None
        for r in rows:
            px, size, n_orders = int(r[B["px"]]), int(r[B["size"]]), int(r[B["n_orders"]])
            action, etype, lvl = int(r[B["action"]]), int(r[B["etype"]]), int(r[B["level"]])
            is_bid = etype == EntryType.BID
            outright = etype in (EntryType.BID, EntryType.OFFER)
            check = outright and action in (NEW, CHANGE, DELETE) and 1 <= lvl <= self.depth_levels
            rank = -1
            if check and action == DELETE:
                # the level number of a Delete refers to the book *before* the deletion
                rank = self._rank(self.book.bids if is_bid else self.book.asks, px, is_bid)
            self._apply_entry(px, size, n_orders, action, etype)
            if etype == EntryType.BOOK_RESET:
                cleared = True
            if check and action != DELETE:
                rank = self._rank(self.book.bids if is_bid else self.book.asks, px, is_bid)
            s = 0 if is_bid else 1
            if check:
                self.n_learn_checks += 1
                checked.append((is_bid, action, lvl, px, rank, size))
                if self.pending_batch[s]:
                    # the first level check after a Delete Thru / From tells whether it took the right levels
                    k2 = (self.pending_batch[s], rank == lvl)
                    self.after_batch[k2] = self.after_batch.get(k2, 0) + 1
                    self.pending_batch[s] = 0
                if rank == lvl:
                    if is_bid:
                        mb |= 1 << (lvl - 1)
                    else:
                        ma |= 1 << (lvl - 1)
            elif outright and action in (DELETE_THRU, DELETE_FROM):
                self.pending_batch[s] = action
            if self.last_seen is not None and outright and action in (NEW, CHANGE, DELETE):
                self.last_seen[(is_bid, px)] = (ts, action, lvl)
            if side_rows is not None and outright:
                side_rows[s].append((action, lvl, px, size, n_orders))
        self._trim()
        if side_rows is not None:
            for s in (0, 1):
                if side_rows[s]:
                    self.side_log[s].append((ts, rpt, tuple(side_rows[s])))
        seen_bid = any(c[0] for c in checked)
        seen_ask = any(not c[0] for c in checked)
        for is_bid, action, lvl, px, rank, size in checked:
            if rank != lvl:
                self.mismatch_by[(is_bid, action, lvl, rank)] = self.mismatch_by.get((is_bid, action, lvl, rank), 0) + 1
                if is_bid:
                    ok_bid, bad_bid = False, True
                else:
                    ok_ask, bad_ask = False, True
        bad_levels = not (ok_bid and ok_ask)
        crossed = bool(self.book.bids) and bool(self.book.asks) and max(self.book.bids) > min(self.book.asks)
        if crossed:
            # not wrong by necessity (a pre-open book may be crossed) but no book to quote from: not trusted
            ok_bid = ok_ask = False
            seen_bid = seen_ask = True
            self.n_learn_crossed += 1
        if cleared:
            self._learn_reset(ts)
        if seen_bid:
            self.streak_bid, self.mask_bid = (self.streak_bid + 1, self.mask_bid | mb) if ok_bid else (0, 0)
        if seen_ask:
            self.streak_ask, self.mask_ask = (self.streak_ask + 1, self.mask_ask | ma) if ok_ask else (0, 0)
        if seen_bid or seen_ask:
            self.n_learn_mismatch += 1 if bad_levels else 0
            for a, v in zip((self.trail_ts, self.trail_sb, self.trail_sa, self.trail_mb, self.trail_ma),
                            (ts, self.streak_bid, self.streak_ask, self.mask_bid, self.mask_ask)):
                a.append(v)
            if bad_levels and self.disagree_log is not None and len(self.disagree_log) < self.max_disagree:
                # prices our book holds at the ranks the feed says the entry should have (what pushes it down)
                extras = []
                for is_bid, action, lvl, px, rank, size in checked:
                    if rank > lvl >= 1:
                        side = sorted(self.book.bids if is_bid else self.book.asks, reverse=is_bid)
                        for x in side[lvl - 1:rank - 1][:3]:
                            seen = self.last_seen.get((is_bid, x)) if self.last_seen is not None else None
                            extras.append((is_bid, x, seen))
                self.disagree_log.append(dict(
                    ts=ts, rpt=rpt, crossed=crossed, entries=checked, book=self._top_snapshot(), extras=extras,
                    before={} if self.side_log is None else
                    {name: list(dq) for name, dq, bad in (("bid", self.side_log[0], bad_bid), ("ask", self.side_log[1], bad_ask)) if bad}))
        trusted = (self.streak_bid >= self.learn_streak and self.streak_ask >= self.learn_streak
                   and self.mask_bid == self.full_levels and self.mask_ask == self.full_levels
                   and bool(self.book.bids) and bool(self.book.asks))
        if trusted and not self.valid:
            self._revalidate(ts)
            if self.first_trusted_ts is None:
                self.first_trusted_ts = ts
        elif self.valid and not trusted and (seen_bid or seen_ask):
            self._invalidate(ts, "learn")
            self.n_learn_untrust += 1
        if self.valid:
            self._emit(ts, transact, mei)

    # ---- driver -------------------------------------------------------------------
    def replay(self, book: np.ndarray, trade: np.ndarray, reset: np.ndarray, status: np.ndarray, snap: np.ndarray,
               t_end: Optional[int] = None, gaps: Optional[np.ndarray] = None) -> ReplayResult:
        """Merge the entry arrays in capture order and replay. Arrays may concatenate several files (sorted by
        name). gaps: the GAP_COLS rows of the same files (channel packet-sequence gaps); without them packet
        loss goes unnoticed."""
        self.t_end = t_end
        # messages that carry a msg_id: book messages (consecutive rows with one id) and trade rows
        if len(book):
            mid = book[:, B["msg_id"]]
            b_start = np.flatnonzero(np.r_[True, mid[1:] != mid[:-1]])
            b_end = np.r_[b_start[1:], len(mid)]
        else:
            b_start = b_end = np.zeros(0, dtype=np.int64)
        n_bm, n_tr = len(b_start), len(trade)
        n_msg = n_bm + n_tr
        # rows without a msg_id, as parallel arrays - source 0 = reset, 1 = snapshot (a message = consecutive rows
        # with identical (ts_ns, seq, sid)), 2 = status, 3 = channel gap; the rows of entry k are [o_i[k], o_end[k])
        if len(snap):
            skey = snap[:, [P["ts_ns"], P["seq"], P["sid"]]]
            p_start = np.flatnonzero(np.r_[True, (skey[1:] != skey[:-1]).any(axis=1)])
            p_end = np.r_[p_start[1:], len(skey)]
        else:
            p_start = p_end = np.zeros(0, dtype=np.int64)
        sources = (reset, snap, status, gaps if gaps is not None else np.zeros((0, len(GAP_COLS)), np.int64))
        n_rows = len(reset) + len(p_start) + len(status) + len(sources[3])
        o_ts = np.zeros(n_rows, dtype=np.int64)
        o_seq = np.zeros(n_rows, dtype=np.int64)
        o_kind = np.zeros(n_rows, dtype=np.int64)
        o_src = np.zeros(n_rows, dtype=np.int64)
        o_i = np.zeros(n_rows, dtype=np.int64)
        o_end = np.zeros(n_rows, dtype=np.int64)
        at = 0
        for src, (ts_c, seq_c, starts, ends) in enumerate((
                (R["ts_ns"], R["seq"], np.arange(len(reset)), np.arange(1, len(reset) + 1)),
                (P["ts_ns"], P["seq"], p_start, p_end),
                (S["ts_ns"], S["seq"], np.arange(len(status)), np.arange(1, len(status) + 1)),
                (G["ts_ns"], G["got"], np.arange(len(sources[3])), np.arange(1, len(sources[3]) + 1)))):
            n = len(starts)
            if n:
                o_ts[at:at + n] = sources[src][starts, ts_c]
                o_seq[at:at + n] = sources[src][starts, seq_c]
                o_kind[at:at + n] = (0, 1, 4, 5)[src]
                o_src[at:at + n] = src
                o_i[at:at + n] = starts
                o_end[at:at + n] = ends
                at += n
        # Messages are processed in capture order, which is the wire order: book and trade parts by msg_id
        # (load_entries offsets the ids per file so files cannot clash). The timestamp cannot give that order -
        # inside one packet the trade summary of an event comes before its book update and carries the smaller
        # RptSeq. Rows without msg_id (channel gaps, resets, status, snapshots) are placed at the start of
        # their packet, so a gap row is handled before the messages of the packet that follows it.
        key = np.zeros(n_msg + n_rows, dtype=np.int64)
        prio = np.zeros(n_msg + n_rows, dtype=np.int64)
        all_ts = np.concatenate([np.concatenate([book[b_start, 0], trade[:, 0]]), o_ts])
        if n_msg:
            cap = np.lexsort((np.arange(n_msg), np.concatenate([book[b_start, B["msg_id"]], trade[:, T["msg_id"]]]).astype(np.int64)))
            rank = np.empty(n_msg, dtype=np.int64)      # capture order: message cap[p] is the p-th message
            rank[cap] = np.arange(n_msg)
            key[:n_msg] = 2 * rank + 1
            if n_rows:
                cap_ts, cap_seq = all_ts[:n_msg][cap], np.concatenate([book[b_start, B["seq"]], trade[:, T["seq"]]])[cap]
                lo = np.searchsorted(cap_ts, o_ts, side="left")
                hi = np.searchsorted(cap_ts, o_ts, side="right")
                pos = lo.copy()
                for j in np.flatnonzero(hi > lo):       # inside one timestamp: the first message of that packet
                    pos[j] += np.searchsorted(cap_seq[lo[j]:hi[j]], o_seq[j], side="left")
                key[n_msg:] = 2 * pos
        if n_rows:
            prio[n_msg:] = np.where(o_kind == 5, 0, np.where(o_kind == 0, 1, np.where(o_kind == 1, 2, 3)))
        order = np.lexsort((np.arange(n_msg + n_rows), prio, key))
        if not self.valid and not self.invalid:
            # cold start: the book is unknown until the first reset / snapshot / BookReset
            self.invalid.append((int(all_ts[order[0]]) if len(order) else 0, -1, "cold"))
        trades_out = array("q")  # 4 values a trade, flat
        status_out = []
        handler = self.on_book_message_learn if self.bootstrap == "learn" else self.on_book_message

        def _indices(arr, step=1 << 20):
            # a slice of about a million indices at a time: no list of 30 M Python ints for a busy day
            for c0 in range(0, len(arr), step):
                yield from arr[c0:c0 + step].tolist()

        for i in _indices(order):
            if i < n_bm:
                rows = book[b_start[i]:b_end[i]]
                handler(int(rows[0, 0]), int(rows[0, B["transact_time"]]), int(rows[0, B["match_event"]]), rows)
            elif i < n_msg:
                r = trade[i - n_bm]
                ts = int(r[0])
                trades_out.extend((ts, int(r[T["px"]]), int(r[T["size"]]), int(r[T["aggressor"]])))
                self.on_trade(ts, int(r[T["rpt_seq"]]))
            else:
                k = i - n_msg
                ts = int(o_ts[k])
                rows = sources[o_src[k]][o_i[k]:o_end[k]]
                kind = o_kind[k]
                if kind == 0:
                    self.on_reset(ts, int(rows[0, R["port"]]), int(rows[0, R["appl_id"]]))
                elif kind == 1:
                    r0 = rows[0]
                    self.on_snapshot(ts, int(r0[P["transact_time"]]), int(r0[P["rpt_seq"]]), rows)
                elif kind == 4:
                    st = int(rows[0, S["status"]])
                    status_out.append([ts, st])
                    self.on_status(ts, st)
                else:
                    g0 = rows[0]
                    self.on_channel_gap(ts, int(g0[G["port"]]), int(g0[G["expected"]]), int(g0[G["got"]]))
        if not self.valid and self.invalid and self.invalid[-1][1] < 0:
            self.invalid[-1] = (self.invalid[-1][0], int(t_end if t_end is not None else -1), self.invalid[-1][2])
        invalid = [iv for iv in self.invalid if (iv[1] < 0 or iv[1] > iv[0])]
        # the results share the buffers' memory (no copy); a new, empty buffer replaces each, so that nothing
        # appends to memory the result still points at
        ev = np.frombuffer(self.events, dtype=np.int64).reshape(-1, len(EV_COLS))
        self.events = array("q")
        tr = np.frombuffer(trades_out, dtype=np.int64).reshape(-1, 4)
        entry_counts: dict = {}
        if len(book):
            u, c = np.unique(book[:, [B["etype"], B["action"]]], axis=0, return_counts=True)
            entry_counts = {(chr(int(e)), int(ac)): int(n) for (e, ac), n in zip(u, c)}
        return ReplayResult(sid=self.sid, events=ev, trades=tr,
                            status=np.asarray(status_out, dtype=np.int64).reshape(-1, 2), gaps=list(self.gaps),
                            invalid=invalid, n_book_msgs=self.n_msgs, n_entries=self.n_entries,
                            n_level_mismatch=self.n_level_mismatch, n_implied_entries=self.n_implied,
                            n_dup_or_old=self.n_dup_old, n_resets=self.n_resets, n_snapshots=self.n_snapshots,
                            n_book_reset_entries=self.n_book_reset, depth_levels=self.depth_levels,
                            bootstrap=self.bootstrap, learn_streak=self.learn_streak,
                            n_learn_checks=self.n_learn_checks, n_learn_mismatch=self.n_learn_mismatch,
                            n_learn_untrust=self.n_learn_untrust,
                            first_trusted_ts=-1 if self.first_trusted_ts is None else int(self.first_trusted_ts),
                            trail_ts=self.trail_ts, trail_sb=self.trail_sb, trail_sa=self.trail_sa,
                            trail_mb=self.trail_mb, trail_ma=self.trail_ma,
                            t_first=-1 if self.t_first is None else int(self.t_first),
                            t_end=-1 if t_end is None else int(t_end),
                            n_learn_crossed=self.n_learn_crossed, learn_mismatch_by=dict(self.mismatch_by),
                            n_gaps_not_ours=self.n_gaps_not_ours, entry_counts=entry_counts,
                            after_batch=dict(self.after_batch))
