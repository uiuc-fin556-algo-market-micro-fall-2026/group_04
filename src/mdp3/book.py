"""MBP book replay for one SecurityID from the compact entry arrays produced by extract.py.

Rules implemented (CME MDP 3.0 – Market by Price, schema v13):
  * Book levels are kept as *sorted price -> (size, n_orders)* maps per side; MDPriceLevel is used only
    as a consistency check, because after a Delete the levels below shift up (and after a New they shift
    down) without being re-sent. MBP10 means depth beyond 10 levels is invisible: stated as a limitation.
  * MDEntryType '0' Bid / '1' Offer are outright liquidity; 'E'/'F' are implied and are ignored for the
    liquidity metrics; 'J' (BookReset) empties both sides for that instrument.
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
  * bootstrap="learn" (BookReplay) is for captures that carry none of these markers: the book starts
    empty at the first captured update, every entry is applied, and the book is trusted once the feed's own
    MDPriceLevel has agreed with the reconstructed rank for `learn_streak` consecutive messages on each
    side. An open design decision (docs/decisions.md D15): validate on real days before relying on it.
  * SecurityStatus30 (halt / close / ready) is carried on every event as `trading` so halted periods
    can be excluded from liquidity statistics.

Everything here is pure Python + numpy (dict ops per entry). It only ever sees the target instrument's
entries (extract.py filtered them), so it is cheap relative to parsing.
"""
from __future__ import annotations

from array import array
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
    trail_ts: array = field(default_factory=lambda: array("q"))   # learn mode trail: (ts, streak_bid, streak_ask)
    trail_sb: array = field(default_factory=lambda: array("q"))   # after every message that carried a check
    trail_sa: array = field(default_factory=lambda: array("q"))
    t_first: int = -1
    t_end: int = -1

    def invalid_for_streak(self, learn_streak: int) -> List[Tuple[int, int, str]]:
        """learn mode: the invalid intervals another threshold would have produced, from the recorded trail
        (the book is trusted wherever both streaks are >= the threshold). Without a trail: the intervals themselves."""
        k = max(1, int(learn_streak))
        if not self.trail_ts or self.bootstrap != "learn":
            return list(self.invalid)
        out: List[Tuple[int, int, str]] = []
        start = self.t_first if self.t_first >= 0 else 0
        for ts, sb, sa in zip(self.trail_ts, self.trail_sb, self.trail_sa):
            if min(sb, sa) >= k and start is not None:
                if ts > start:
                    out.append((start, ts, "learn"))
                start = None
            elif min(sb, sa) < k and start is None:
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
                 bootstrap: str = "reset", learn_streak: int = 100,
                 disagree_log: Optional[list] = None, max_disagree: int = 50):
        """bootstrap = "reset": the book is trusted only after a ChannelReset4 re-send, a 'J' entry or a
        snapshot (the protocol's own markers). bootstrap = "learn": for captures that carry none of these
        markers - the book starts empty at the first captured update, every entry is applied, and the book
        is trusted once on *each* side the last `learn_streak` level-carrying messages in a row agreed with
        the feed's own MDPriceLevel (a resting order we never saw makes the feed's level number disagree
        with ours). A packet loss, a crossed book or a disagreeing message drops trust and the book
        re-learns. Open, see docs/decisions.md D15: validate on real days before using it for any figure.

        disagree_log: a list; in learn mode the first `max_disagree` messages whose level check failed are
        appended to it with the book as it stood afterwards (diagnostics for real data, not for builds)."""
        if bootstrap not in ("reset", "learn"):
            raise ValueError(f"unknown bootstrap mode: {bootstrap!r}")
        self.sid = int(sid)
        self.depth_levels = int(depth_levels)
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
        self.events: List[list] = []
        # learn mode: per-side streak of agreeing level-carrying messages, and the trail of those streaks
        # (ts, streak_bid, streak_ask) so that other thresholds can be evaluated without a second replay
        self.streak_bid = 0
        self.streak_ask = 0
        self.n_learn_checks = 0
        self.n_learn_mismatch = 0
        self.n_learn_untrust = 0
        self.first_trusted_ts: Optional[int] = None
        self.t_first: Optional[int] = None
        self.t_end: Optional[int] = None
        self.trail_ts, self.trail_sb, self.trail_sa = array("q"), array("q"), array("q")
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
        elif action == DELETE_THRU:  # delete this level and every worse level
            worse = (lambda k: k <= px) if etype == EntryType.BID else (lambda k: k >= px)
            for k in [k for k in side if worse(k)]:
                del side[k]
        elif action == DELETE_FROM:  # delete every level worse than this price
            worse = (lambda k: k < px) if etype == EntryType.BID else (lambda k: k > px)
            for k in [k for k in side if worse(k)]:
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
        self.events.append([ts, transact, mei, 1 if self.trading else 0, bpx, bsz, bn, apx, asz, an,
                            bdepth, adepth, blv, alv, mid, spread])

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
        self._check_levels(rows)
        self._emit(ts, transact, mei)

    # ---- learn mode: captures that carry no reset markers ---------------------------
    def _learn_reset(self, ts: int):
        """learn mode: the book was cleared or a gap was seen, so both streaks start over."""
        self.streak_bid = self.streak_ask = 0
        self.trail_ts.append(ts)
        self.trail_sb.append(0)
        self.trail_sa.append(0)

    def _rank(self, side: Dict[int, Tuple[int, int]], px: int, is_bid: bool) -> int:
        """1-based position of px on its side in the reconstructed book (0 if px is not there)."""
        if px not in side:
            return 0
        return 1 + sum(1 for k in side if (k > px if is_bid else k < px))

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
        cleared = False
        checked: List[Tuple[bool, int, int, int, int, int]] = []  # (is_bid, action, level, px, our_rank, size)
        for r in rows:
            px, size, n_orders = int(r[B["px"]]), int(r[B["size"]]), int(r[B["n_orders"]])
            action, etype, lvl = int(r[B["action"]]), int(r[B["etype"]]), int(r[B["level"]])
            is_bid = etype == EntryType.BID
            check = etype in (EntryType.BID, EntryType.OFFER) and action in (NEW, CHANGE, DELETE) \
                and 1 <= lvl <= self.depth_levels
            rank = -1
            if check and action == DELETE:
                # the level number of a Delete refers to the book *before* the deletion
                rank = self._rank(self.book.bids if is_bid else self.book.asks, px, is_bid)
            self._apply_entry(px, size, n_orders, action, etype)
            if etype == EntryType.BOOK_RESET:
                cleared = True
            if check and action != DELETE:
                rank = self._rank(self.book.bids if is_bid else self.book.asks, px, is_bid)
            if check:
                self.n_learn_checks += 1
                checked.append((is_bid, action, lvl, px, rank, size))
        seen_bid = any(c[0] for c in checked)
        seen_ask = any(not c[0] for c in checked)
        for is_bid, action, lvl, px, rank, size in checked:
            if rank != lvl:
                self.mismatch_by[(is_bid, action, lvl, rank)] = self.mismatch_by.get((is_bid, action, lvl, rank), 0) + 1
                if is_bid:
                    ok_bid = False
                else:
                    ok_ask = False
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
            self.streak_bid = self.streak_bid + 1 if ok_bid else 0
        if seen_ask:
            self.streak_ask = self.streak_ask + 1 if ok_ask else 0
        if seen_bid or seen_ask:
            self.n_learn_mismatch += 1 if bad_levels else 0
            self.trail_ts.append(ts)
            self.trail_sb.append(self.streak_bid)
            self.trail_sa.append(self.streak_ask)
            if bad_levels and self.disagree_log is not None and len(self.disagree_log) < self.max_disagree:
                self.disagree_log.append(dict(ts=ts, rpt=rpt, crossed=crossed, entries=checked, book=self._top_snapshot()))
        trusted = (self.streak_bid >= self.learn_streak and self.streak_ask >= self.learn_streak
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
        parts = []
        if len(book):
            # split into messages: consecutive rows with the same msg_id
            mid = book[:, B["msg_id"]]
            starts = np.flatnonzero(np.r_[True, mid[1:] != mid[:-1]])
            ends = np.r_[starts[1:], len(mid)]
            for s, e in zip(starts, ends):
                parts.append((int(book[s, B["ts_ns"]]), 2, s, book[s:e]))
        if len(trade):
            for i in range(len(trade)):
                parts.append((int(trade[i, T["ts_ns"]]), 3, i, trade[i:i + 1]))
        if len(reset):
            for i in range(len(reset)):
                parts.append((int(reset[i, R["ts_ns"]]), 0, i, reset[i:i + 1]))
        if len(status):
            for i in range(len(status)):
                parts.append((int(status[i, S["ts_ns"]]), 4, i, status[i:i + 1]))
        if len(snap):
            # one snapshot message = consecutive rows with identical (ts_ns, seq, sid)
            key = snap[:, [P["ts_ns"], P["seq"], P["sid"]]]
            starts = np.flatnonzero(np.r_[True, (key[1:] != key[:-1]).any(axis=1)])
            ends = np.r_[starts[1:], len(key)]
            for s, e in zip(starts, ends):
                parts.append((int(snap[s, P["ts_ns"]]), 1, s, snap[s:e]))
        if gaps is not None and len(gaps):
            for i in range(len(gaps)):
                parts.append((int(gaps[i, G["ts_ns"]]), 5, i, gaps[i:i + 1]))
        # stable order: time, then priority (channel gap < channel reset < snapshot < book < trade < status),
        # then arrival. A gap row carries the time of the first packet *after* the gap, so it is handled
        # before the messages of that packet.
        order = sorted(range(len(parts)), key=lambda i: (parts[i][0], -1 if parts[i][1] == 5 else parts[i][1], i))
        if not self.valid and not self.invalid:
            # cold start: the book is unknown until the first reset / snapshot / BookReset
            self.invalid.append((parts[order[0]][0] if order else 0, -1, "cold"))
        trades_out = []
        status_out = []
        for i in order:
            ts, kind, _, rows = parts[i]
            if kind == 0:
                self.on_reset(ts, int(rows[0, R["port"]]), int(rows[0, R["appl_id"]]))
            elif kind == 1:
                r0 = rows[0]
                self.on_snapshot(ts, int(r0[P["transact_time"]]), int(r0[P["rpt_seq"]]), rows)
            elif kind == 2:
                handler = self.on_book_message_learn if self.bootstrap == "learn" else self.on_book_message
                handler(ts, int(rows[0, B["transact_time"]]), int(rows[0, B["match_event"]]), rows)
            elif kind == 3:
                r = rows[0]
                trades_out.append([ts, int(r[T["px"]]), int(r[T["size"]]), int(r[T["aggressor"]])])
                self.on_trade(ts, int(r[T["rpt_seq"]]))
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
        ev = np.asarray(self.events, dtype=np.int64).reshape(-1, len(EV_COLS))
        return ReplayResult(sid=self.sid, events=ev, trades=np.asarray(trades_out, dtype=np.int64).reshape(-1, 4),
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
                            t_first=-1 if self.t_first is None else int(self.t_first),
                            t_end=-1 if t_end is None else int(t_end),
                            n_learn_crossed=self.n_learn_crossed, learn_mismatch_by=dict(self.mismatch_by),
                            n_gaps_not_ours=self.n_gaps_not_ours)
