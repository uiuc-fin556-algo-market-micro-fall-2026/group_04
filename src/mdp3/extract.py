"""Framing + field extraction: pcap bytes -> numpy arrays.

Layers (all little-endian on the wire):
    pcap record (16 B header) -> Ethernet(14)/IPv4/UDP(8) -> MDP 3.0 packet header (12 B:
    MsgSeqNum u32, SendingTime u64 ns) -> repeated SBE messages, each prefixed by MsgSize u16
    (total length incl. itself), then the 8-byte SBE header (blockLength, templateId, schemaId,
    version), then body/groups.

The hot loop is numba-compiled when numba is available (pip install numba) and falls back to the
identical pure-Python function otherwise (~20x slower; fine for tests and one-file pilots).

Outputs are struct-of-arrays int64 matrices (one row per record), column order documented in
``COLS``. No Python objects are created inside the loop; filtering by UDP port (channel) and by
SecurityID happens inside the loop so only what the book stage needs is materialised.

Packet-level MsgSeqNum gaps are detected per channel (port) inside the loop as well.
"""
from __future__ import annotations

import os
import subprocess
import sys
from typing import Iterable, List, Optional

import numpy as np

from .schema import Layout, flat_offsets, load_layout

try:  # optional acceleration
    from numba import njit
    _HAVE_NUMBA = True
except Exception:  # pragma: no cover
    _HAVE_NUMBA = False

try:
    import zstandard as _zstd  # optional
except Exception:  # pragma: no cover
    _zstd = None

# ---- column indices (ABI: the kernel and the book stage share them) ----------
BOOK_COLS = ["ts_ns", "msg_id", "port", "seq", "send_time", "transact_time", "match_event", "sid",
             "px", "size", "rpt_seq", "n_orders", "level", "action", "etype"]
TRADE_COLS = ["ts_ns", "msg_id", "port", "seq", "send_time", "transact_time", "match_event", "sid",
              "px", "size", "rpt_seq", "n_orders", "aggressor", "entry_id"]
RESET_COLS = ["ts_ns", "port", "seq", "transact_time", "appl_id", "match_event"]
STATUS_COLS = ["ts_ns", "port", "seq", "transact_time", "sid", "status"]
SNAP_COLS = ["ts_ns", "port", "seq", "last_seq_processed", "sid", "rpt_seq", "transact_time",
             "px", "size", "n_orders", "level", "etype"]
GAP_COLS = ["ts_ns", "port", "expected", "got", "missing"]

NCOL = dict(book=len(BOOK_COLS), trade=len(TRADE_COLS), reset=len(RESET_COLS), status=len(STATUS_COLS),
            snap=len(SNAP_COLS), gap=len(GAP_COLS))
NSTAT = 6  # book, trade, reset, status, snap, gap

PCAP_MAGIC_NS_LE = 0xA1B23C4D
PCAP_MAGIC_US_LE = 0xA1B2C3D4
PCAP_MAGIC_NS_BE = 0x4D3CB2A1
PCAP_MAGIC_US_BE = 0xD4C3B2A1

# offset vector indices produced by schema.flat_offsets()
O_RESET_BL, O_RESET_TT, O_RESET_APPL, O_RESET_GBL = 0, 1, 2, 3
O_STATUS_BL, O_STATUS_TT, O_STATUS_SID, O_STATUS_ST = 4, 5, 6, 7
O_BOOK_BL, O_BOOK_TT, O_BOOK_MEI, O_BOOK_GBL = 8, 9, 10, 11
O_BOOK_PX, O_BOOK_SZ, O_BOOK_SID, O_BOOK_RPT, O_BOOK_NORD, O_BOOK_LVL, O_BOOK_ACT, O_BOOK_TYP = 12, 13, 14, 15, 16, 17, 18, 19
O_TRADE_BL, O_TRADE_TT, O_TRADE_MEI, O_TRADE_GBL = 20, 21, 22, 23
O_TRADE_PX, O_TRADE_SZ, O_TRADE_SID, O_TRADE_RPT, O_TRADE_NORD, O_TRADE_AGG, O_TRADE_ACT = 24, 25, 26, 27, 28, 29, 30
O_SNAP_BL, O_SNAP_LSQ, O_SNAP_SID, O_SNAP_RPT, O_SNAP_TT = 31, 32, 33, 34, 35
O_SNAP_GBL, O_SNAP_PX, O_SNAP_SZ, O_SNAP_NORD, O_SNAP_LVL, O_SNAP_TYP = 36, 37, 38, 39, 40, 41

T_RESET, T_STATUS, T_BOOK, T_TRADE, T_SNAPSHOT = 4, 30, 46, 48, 52


def _scan_kernel(buf, start, nano, off, ver_expect, sids, ports, counts, book, trade, reset, status, snap, gap,
                 last_seq, have_last, msg_counter):
    """Scan buf[start:] for whole pcap records; return (offset of first unparsed byte, msg_counter).

    buf: uint8 array. counts: int64[NSTAT] in/out. *: int64 2-D output matrices, grown by the caller.
    last_seq: uint32[512] indexed by port-14000; have_last: bool[512]. All state is passed in so the
    caller can retry a chunk with larger outputs without losing gap tracking (it snapshots them).
    """
    n = len(buf)  # works for both numpy arrays (numba) and bytes (pure-Python fallback)
    pos = start
    nsids = sids.shape[0]
    nports = ports.shape[0]
    port_lo = 14000
    while pos + 16 <= n:
        sec = (buf[pos] | (buf[pos + 1] << 8) | (buf[pos + 2] << 16) | (buf[pos + 3] << 24)) & 0xFFFFFFFF
        frac = (buf[pos + 4] | (buf[pos + 5] << 8) | (buf[pos + 6] << 16) | (buf[pos + 7] << 24)) & 0xFFFFFFFF
        incl = (buf[pos + 8] | (buf[pos + 9] << 8) | (buf[pos + 10] << 16) | (buf[pos + 11] << 24)) & 0xFFFFFFFF
        if incl == 0 or incl > 262144 or pos + 16 + incl > n:
            break  # partial (or absurd) record: wait for more bytes
        ts = sec * 1000000000 + (frac if nano else frac * 1000)
        f = pos + 16
        pos += 16 + incl
        end = f + incl
        if end - f < 42:
            continue
        if buf[f + 12] == 0x81 and buf[f + 13] == 0x00:  # 802.1Q VLAN tag
            f += 4
        if buf[f + 12] != 0x08 or buf[f + 13] != 0x00:  # not IPv4
            continue
        ihl = (buf[f + 14] & 0x0F) * 4
        if buf[f + 23] != 17:  # not UDP
            continue
        if (buf[f + 20] & 0x1F) != 0 or (buf[f + 21] & 0xE0) != 0:  # non-first fragment
            continue
        udp = f + 14 + ihl
        if udp + 8 > end:
            continue
        dport = (buf[udp + 2] << 8) | buf[udp + 3]  # network byte order
        if nports > 0:
            ok = False
            for q in range(nports):
                if ports[q] == dport:
                    ok = True
            if not ok:
                continue
        ulen = (buf[udp + 4] << 8) | buf[udp + 5]  # network byte order
        p0 = udp + 8
        p1 = udp + ulen
        if p1 > end:
            p1 = end
        plen = p1 - p0
        if plen < 12:
            continue
        seq = (buf[p0] | (buf[p0 + 1] << 8) | (buf[p0 + 2] << 16) | (buf[p0 + 3] << 24)) & 0xFFFFFFFF
        stime = (buf[p0 + 4] | (buf[p0 + 5] << 8) | (buf[p0 + 6] << 16) | (buf[p0 + 7] << 24)
                 | (buf[p0 + 8] << 32) | (buf[p0 + 9] << 40) | (buf[p0 + 10] << 48) | (buf[p0 + 11] << 56))
        idx = dport - port_lo
        if idx >= 0 and idx < 512:
            if have_last[idx]:
                expected = (last_seq[idx] + 1) & 0xFFFFFFFF
                if seq > expected:
                    r = counts[5]
                    if r < gap.shape[0]:
                        gap[r, 0] = ts
                        gap[r, 1] = dport
                        gap[r, 2] = expected
                        gap[r, 3] = seq
                        gap[r, 4] = (seq - expected) & 0xFFFFFFFF
                    counts[5] += 1
            last_seq[idx] = seq
            have_last[idx] = True
        # ---- messages ----
        i = 12
        while i + 2 <= plen:
            size = buf[p0 + i] | (buf[p0 + i + 1] << 8)
            if size < 10 or i + size > plen:
                break
            ver = buf[p0 + i + 8] | (buf[p0 + i + 9] << 8)
            if ver == ver_expect:
                sch = buf[p0 + i + 6] | (buf[p0 + i + 7] << 8)
                tid = buf[p0 + i + 4] | (buf[p0 + i + 5] << 8)
                body = p0 + i + 10
                bend = p0 + i + size
                if sch == 1 and tid == T_BOOK:
                    transact = (buf[body + off[O_BOOK_TT]] | (buf[body + off[O_BOOK_TT] + 1] << 8)
                                | (buf[body + off[O_BOOK_TT] + 2] << 16) | (buf[body + off[O_BOOK_TT] + 3] << 24)
                                | (buf[body + off[O_BOOK_TT] + 4] << 32) | (buf[body + off[O_BOOK_TT] + 5] << 40)
                                | (buf[body + off[O_BOOK_TT] + 6] << 48) | (buf[body + off[O_BOOK_TT] + 7] << 56))
                    mei = buf[body + off[O_BOOK_MEI]]
                    g = body + off[O_BOOK_BL]
                    if g + 3 <= bend:
                        ent_bl = buf[g] | (buf[g + 1] << 8)
                        ng = buf[g + 2]
                        g += 3
                        mid = msg_counter
                        msg_counter += 1
                        for k in range(ng):
                            if ent_bl < 1 or g + ent_bl > bend:
                                break
                            sid = (buf[g + off[O_BOOK_SID]] | (buf[g + off[O_BOOK_SID] + 1] << 8)
                                   | (buf[g + off[O_BOOK_SID] + 2] << 16) | (buf[g + off[O_BOOK_SID] + 3] << 24))
                            if sid >= 0x80000000:
                                sid -= 0x100000000
                            hit = nsids == 0
                            for s in range(nsids):
                                if sids[s] == sid:
                                    hit = True
                            if hit:
                                r = counts[0]
                                if r < book.shape[0]:
                                    q = g + off[O_BOOK_PX]
                                    book[r, 0] = ts
                                    book[r, 1] = mid
                                    book[r, 2] = dport
                                    book[r, 3] = seq
                                    book[r, 4] = stime
                                    book[r, 5] = transact
                                    book[r, 6] = mei
                                    book[r, 7] = sid
                                    book[r, 8] = (buf[q] | (buf[q + 1] << 8) | (buf[q + 2] << 16) | (buf[q + 3] << 24)
                                                 | (buf[q + 4] << 32) | (buf[q + 5] << 40) | (buf[q + 6] << 48) | (buf[q + 7] << 56))
                                    book[r, 9] = buf[g + off[O_BOOK_SZ]] | (buf[g + off[O_BOOK_SZ] + 1] << 8) | (buf[g + off[O_BOOK_SZ] + 2] << 16) | (buf[g + off[O_BOOK_SZ] + 3] << 24)
                                    book[r, 10] = buf[g + off[O_BOOK_RPT]] | (buf[g + off[O_BOOK_RPT] + 1] << 8) | (buf[g + off[O_BOOK_RPT] + 2] << 16) | (buf[g + off[O_BOOK_RPT] + 3] << 24)
                                    book[r, 11] = buf[g + off[O_BOOK_NORD]] | (buf[g + off[O_BOOK_NORD] + 1] << 8) | (buf[g + off[O_BOOK_NORD] + 2] << 16) | (buf[g + off[O_BOOK_NORD] + 3] << 24)
                                    book[r, 12] = buf[g + off[O_BOOK_LVL]]
                                    book[r, 13] = buf[g + off[O_BOOK_ACT]]
                                    book[r, 14] = buf[g + off[O_BOOK_TYP]]
                                counts[0] += 1
                            g += ent_bl
                elif sch == 1 and tid == T_TRADE:
                    transact = (buf[body + off[O_TRADE_TT]] | (buf[body + off[O_TRADE_TT] + 1] << 8)
                                | (buf[body + off[O_TRADE_TT] + 2] << 16) | (buf[body + off[O_TRADE_TT] + 3] << 24)
                                | (buf[body + off[O_TRADE_TT] + 4] << 32) | (buf[body + off[O_TRADE_TT] + 5] << 40)
                                | (buf[body + off[O_TRADE_TT] + 6] << 48) | (buf[body + off[O_TRADE_TT] + 7] << 56))
                    mei = buf[body + off[O_TRADE_MEI]]
                    g = body + off[O_TRADE_BL]
                    if g + 3 <= bend:
                        ent_bl = buf[g] | (buf[g + 1] << 8)
                        ng = buf[g + 2]
                        g += 3
                        mid = msg_counter
                        msg_counter += 1
                        for k in range(ng):
                            if ent_bl < 1 or g + ent_bl > bend:
                                break
                            sid = (buf[g + off[O_TRADE_SID]] | (buf[g + off[O_TRADE_SID] + 1] << 8)
                                   | (buf[g + off[O_TRADE_SID] + 2] << 16) | (buf[g + off[O_TRADE_SID] + 3] << 24))
                            if sid >= 0x80000000:
                                sid -= 0x100000000
                            hit = nsids == 0
                            for s in range(nsids):
                                if sids[s] == sid:
                                    hit = True
                            if hit:
                                r = counts[1]
                                if r < trade.shape[0]:
                                    q = g + off[O_TRADE_PX]
                                    trade[r, 0] = ts
                                    trade[r, 1] = mid
                                    trade[r, 2] = dport
                                    trade[r, 3] = seq
                                    trade[r, 4] = stime
                                    trade[r, 5] = transact
                                    trade[r, 6] = mei
                                    trade[r, 7] = sid
                                    trade[r, 8] = (buf[q] | (buf[q + 1] << 8) | (buf[q + 2] << 16) | (buf[q + 3] << 24)
                                                   | (buf[q + 4] << 32) | (buf[q + 5] << 40) | (buf[q + 6] << 48) | (buf[q + 7] << 56))
                                    trade[r, 9] = buf[g + off[O_TRADE_SZ]] | (buf[g + off[O_TRADE_SZ] + 1] << 8) | (buf[g + off[O_TRADE_SZ] + 2] << 16) | (buf[g + off[O_TRADE_SZ] + 3] << 24)
                                    trade[r, 10] = buf[g + off[O_TRADE_RPT]] | (buf[g + off[O_TRADE_RPT] + 1] << 8) | (buf[g + off[O_TRADE_RPT] + 2] << 16) | (buf[g + off[O_TRADE_RPT] + 3] << 24)
                                    trade[r, 11] = buf[g + off[O_TRADE_NORD]] | (buf[g + off[O_TRADE_NORD] + 1] << 8) | (buf[g + off[O_TRADE_NORD] + 2] << 16) | (buf[g + off[O_TRADE_NORD] + 3] << 24)
                                    trade[r, 12] = buf[g + off[O_TRADE_AGG]]
                                    trade[r, 13] = buf[g + 26] | (buf[g + 27] << 8) | (buf[g + 28] << 16) | (buf[g + 29] << 24)
                                counts[1] += 1
                            g += ent_bl
                elif sch == 1 and tid == T_RESET:
                    transact = (buf[body + off[O_RESET_TT]] | (buf[body + off[O_RESET_TT] + 1] << 8)
                                | (buf[body + off[O_RESET_TT] + 2] << 16) | (buf[body + off[O_RESET_TT] + 3] << 24)
                                | (buf[body + off[O_RESET_TT] + 4] << 32) | (buf[body + off[O_RESET_TT] + 5] << 40)
                                | (buf[body + off[O_RESET_TT] + 6] << 48) | (buf[body + off[O_RESET_TT] + 7] << 56))
                    mei = buf[body + 8]
                    g = body + off[O_RESET_BL]
                    if g + 3 <= bend:
                        ent_bl = buf[g] | (buf[g + 1] << 8)
                        ng = buf[g + 2]
                        g += 3
                        for k in range(ng):
                            if ent_bl < 1 or g + ent_bl > bend:
                                break
                            r = counts[2]
                            if r < reset.shape[0]:
                                reset[r, 0] = ts
                                reset[r, 1] = dport
                                reset[r, 2] = seq
                                reset[r, 3] = transact
                                reset[r, 4] = buf[g + off[O_RESET_APPL]] | (buf[g + off[O_RESET_APPL] + 1] << 8)
                                reset[r, 5] = mei
                            counts[2] += 1
                            g += ent_bl
                elif sch == 1 and tid == T_STATUS:
                    transact = (buf[body + off[O_STATUS_TT]] | (buf[body + off[O_STATUS_TT] + 1] << 8)
                                | (buf[body + off[O_STATUS_TT] + 2] << 16) | (buf[body + off[O_STATUS_TT] + 3] << 24)
                                | (buf[body + off[O_STATUS_TT] + 4] << 32) | (buf[body + off[O_STATUS_TT] + 5] << 40)
                                | (buf[body + off[O_STATUS_TT] + 6] << 48) | (buf[body + off[O_STATUS_TT] + 7] << 56))
                    q = body + off[O_STATUS_SID]
                    sid = buf[q] | (buf[q + 1] << 8) | (buf[q + 2] << 16) | (buf[q + 3] << 24)
                    if sid >= 0x80000000:
                        sid -= 0x100000000
                    hit = nsids == 0
                    for s in range(nsids):
                        if sids[s] == sid:
                            hit = True
                    if hit:
                        r = counts[3]
                        if r < status.shape[0]:
                            status[r, 0] = ts
                            status[r, 1] = dport
                            status[r, 2] = seq
                            status[r, 3] = transact
                            status[r, 4] = sid
                            status[r, 5] = buf[body + off[O_STATUS_ST]]
                        counts[3] += 1
                elif sch == 1 and tid == T_SNAPSHOT:
                    q = body + off[O_SNAP_SID]
                    sid = buf[q] | (buf[q + 1] << 8) | (buf[q + 2] << 16) | (buf[q + 3] << 24)
                    if sid >= 0x80000000:
                        sid -= 0x100000000
                    hit = nsids == 0
                    for s in range(nsids):
                        if sids[s] == sid:
                            hit = True
                    if hit:
                        g = body + off[O_SNAP_BL]
                        if g + 3 <= bend:
                            ent_bl = buf[g] | (buf[g + 1] << 8)
                            ng = buf[g + 2]
                            g += 3
                            for k in range(ng):
                                if ent_bl < 1 or g + ent_bl > bend:
                                    break
                                r = counts[4]
                                if r < snap.shape[0]:
                                    q2 = g + off[O_SNAP_PX]
                                    snap[r, 0] = ts
                                    snap[r, 1] = dport
                                    snap[r, 2] = seq
                                    snap[r, 3] = buf[body + off[O_SNAP_LSQ]] | (buf[body + off[O_SNAP_LSQ] + 1] << 8) | (buf[body + off[O_SNAP_LSQ] + 2] << 16) | (buf[body + off[O_SNAP_LSQ] + 3] << 24)
                                    snap[r, 4] = sid
                                    snap[r, 5] = buf[body + off[O_SNAP_RPT]] | (buf[body + off[O_SNAP_RPT] + 1] << 8) | (buf[body + off[O_SNAP_RPT] + 2] << 16) | (buf[body + off[O_SNAP_RPT] + 3] << 24)
                                    snap[r, 6] = (buf[body + off[O_SNAP_TT]] | (buf[body + off[O_SNAP_TT] + 1] << 8)
                                                  | (buf[body + off[O_SNAP_TT] + 2] << 16) | (buf[body + off[O_SNAP_TT] + 3] << 24)
                                                  | (buf[body + off[O_SNAP_TT] + 4] << 32) | (buf[body + off[O_SNAP_TT] + 5] << 40)
                                                  | (buf[body + off[O_SNAP_TT] + 6] << 48) | (buf[body + off[O_SNAP_TT] + 7] << 56))
                                    snap[r, 7] = (buf[q2] | (buf[q2 + 1] << 8) | (buf[q2 + 2] << 16) | (buf[q2 + 3] << 24)
                                                  | (buf[q2 + 4] << 32) | (buf[q2 + 5] << 40) | (buf[q2 + 6] << 48) | (buf[q2 + 7] << 56))
                                    snap[r, 8] = buf[g + off[O_SNAP_SZ]] | (buf[g + off[O_SNAP_SZ] + 1] << 8) | (buf[g + off[O_SNAP_SZ] + 2] << 16) | (buf[g + off[O_SNAP_SZ] + 3] << 24)
                                    snap[r, 9] = buf[g + off[O_SNAP_NORD]] | (buf[g + off[O_SNAP_NORD] + 1] << 8) | (buf[g + off[O_SNAP_NORD] + 2] << 16) | (buf[g + off[O_SNAP_NORD] + 3] << 24)
                                    snap[r, 10] = buf[g + off[O_SNAP_LVL]]
                                    snap[r, 11] = buf[g + off[O_SNAP_TYP]]
                                counts[4] += 1
                                g += ent_bl
            i += size
    return pos, msg_counter


if _HAVE_NUMBA:
    _scan = njit(cache=True)(_scan_kernel)
else:  # pragma: no cover
    _scan = _scan_kernel


def have_numba() -> bool:
    return _HAVE_NUMBA


# ---- inventory: which channels / templates a file contains (no decoding) -----------------
def _inventory_kernel(buf, start, nano, per_port, per_tid, per_ver, totals):
    """Count packets and MDP messages per UDP port, per templateId and per schema version.
    per_port: int64[65536], per_tid: int64[1024], per_ver: int64[64], totals: int64[4] = packets, udp, mdp_msgs, bytes."""
    n = len(buf)
    pos = start
    while pos + 16 <= n:
        incl = (buf[pos + 8] | (buf[pos + 9] << 8) | (buf[pos + 10] << 16) | (buf[pos + 11] << 24)) & 0xFFFFFFFF
        if incl == 0 or incl > 262144 or pos + 16 + incl > n:
            break
        f = pos + 16
        pos += 16 + incl
        end = f + incl
        if end - f < 42:
            continue
        if buf[f + 12] == 0x81 and buf[f + 13] == 0x00:
            f += 4
        if buf[f + 12] != 0x08 or buf[f + 13] != 0x00 or buf[f + 23] != 17:
            continue
        ihl = (buf[f + 14] & 0x0F) * 4
        udp = f + 14 + ihl
        if udp + 8 > end:
            continue
        dport = (buf[udp + 2] << 8) | buf[udp + 3]  # network byte order
        ulen = (buf[udp + 4] << 8) | buf[udp + 5]  # network byte order
        p0 = udp + 8
        p1 = min(udp + ulen, end)
        plen = p1 - p0
        if plen < 12:
            continue
        totals[0] += 1
        per_port[dport] += 1
        totals[3] += incl
        i = 12
        while i + 2 <= plen:
            size = buf[p0 + i] | (buf[p0 + i + 1] << 8)
            if size < 10 or i + size > plen:
                break
            sch = buf[p0 + i + 6] | (buf[p0 + i + 7] << 8)
            tid = buf[p0 + i + 4] | (buf[p0 + i + 5] << 8)
            ver = buf[p0 + i + 8] | (buf[p0 + i + 9] << 8)
            if sch == 1:
                if tid < 1024:
                    per_tid[tid] += 1
                if ver < 64:
                    per_ver[ver] += 1
                totals[2] += 1
            i += size
    return pos


_inv = njit(cache=True)(_inventory_kernel) if _HAVE_NUMBA else _inventory_kernel


def inventory_file(path: str, chunk_bytes: int = 1 << 24) -> dict:
    """Per-file summary: packets, MDP messages, packets per UDP port (= 14000 + channel), messages per template."""
    per_port = np.zeros(65536, dtype=np.int64)
    per_tid = np.zeros(1024, dtype=np.int64)
    per_ver = np.zeros(64, dtype=np.int64)
    totals = np.zeros(4, dtype=np.int64)
    carry = b""
    first = True
    for chunk in _read_chunks(path, chunk_bytes):
        if first:
            if len(chunk) < 24:
                carry += chunk
                continue
            chunk = chunk[24:]
            first = False
        raw = carry + chunk
        buf = np.frombuffer(raw, dtype=np.uint8) if _HAVE_NUMBA else raw
        pos = _inv(buf, 0, True, per_port, per_tid, per_ver, totals)
        carry = raw[pos:]
    ports = {int(p): int(c) for p, c in zip(np.flatnonzero(per_port), per_port[per_port > 0]) if 14000 <= p < 14500}
    return dict(file=path, packets=int(totals[0]), mdp_messages=int(totals[2]), bytes=int(totals[3]),
                channels={str(p - 14000): dict(port=int(p), packets=int(c)) for p, c in sorted(ports.items(), key=lambda kv: -kv[1])},
                other_ports={int(p): int(c) for p, c in zip(np.flatnonzero(per_port), per_port[per_port > 0]) if not (14000 <= p < 14500)},
                templates={int(t): int(c) for t, c in sorted(enumerate(per_tid), key=lambda kv: -kv[1]) if c > 0},
                schema_versions={int(v): int(c) for v, c in enumerate(per_ver) if c > 0})


# ---- streaming source ---------------------------------------------------------
def _read_chunks(path: str, chunk_bytes: int) -> Iterable[bytes]:
    """Yield successive byte chunks of the *decompressed* pcap (.zst via zstandard module or `zstd -dc`)."""
    if path.endswith(".zst"):
        if _zstd is not None:
            with open(path, "rb") as fh:
                reader = _zstd.ZstdDecompressor().stream_reader(fh, read_across_frames=True)
                while True:
                    b = reader.read(chunk_bytes)
                    if not b:
                        break
                    yield b
        else:
            proc = subprocess.Popen(["zstd", "-dc", path], stdout=subprocess.PIPE, bufsize=0)
            try:
                fd = proc.stdout.fileno()
                while True:
                    b = os.read(fd, chunk_bytes)
                    if not b:
                        break
                    yield b
            finally:
                proc.stdout.close()
                proc.wait()
    else:
        with open(path, "rb") as fh:
            while True:
                b = fh.read(chunk_bytes)
                if not b:
                    break
                yield b


def _sniff_pcap_magic(first4: bytes):
    if len(first4) < 4:
        raise ValueError("empty pcap")
    magic = int.from_bytes(first4, "little")
    if magic in (PCAP_MAGIC_NS_LE, PCAP_MAGIC_NS_BE):
        return True
    if magic in (PCAP_MAGIC_US_LE, PCAP_MAGIC_US_BE):
        return False
    raise ValueError(f"not a classic pcap header (magic={magic:#x}); pcapng is not supported")


class Extraction:
    """Result of scanning one or more pcap chunks: trimmed arrays + counters."""

    def __init__(self, book, trade, reset, status, snap, gap, dropped):
        self.book, self.trade, self.reset, self.status, self.snap, self.gap = book, trade, reset, status, snap, gap
        self.dropped = dropped  # rows dropped because outputs were full (should be 0 after retries)

    def summary(self) -> dict:
        return dict(book=len(self.book), trade=len(self.trade), reset=len(self.reset), status=len(self.status),
                    snap=len(self.snap), gap=len(self.gap), dropped=self.dropped)


class Scanner:
    """Stateful scanner: keeps channel sequence state and output buffers across chunks."""

    def __init__(self, sids=(), ports=(), layout: Optional[Layout] = None, chunk_bytes=1 << 24):
        self.layout = layout or load_layout()
        self.off = np.asarray(flat_offsets(self.layout), dtype=np.int64)
        self.sids = np.asarray(sorted(set(int(s) for s in sids)), dtype=np.int64)
        self.ports = np.asarray(sorted(set(int(p) for p in ports)), dtype=np.int64)
        self.chunk_bytes = int(chunk_bytes)
        self.last_seq = np.zeros(512, dtype=np.int64)
        self.have_last = np.zeros(512, dtype=np.bool_)
        self.msg_counter = 0
        self._parts = {k: [] for k in NCOL}
        self.n_packets_seen = 0

    def _alloc(self, nbytes: int, scale: int = 1):
        # capacities: book entries are >= 32 B each on the wire and only target sids pass, so //256 is generous;
        # `scale` grows on retry (rare) when a chunk carries more target entries than expected.
        nb = max(nbytes, 1 << 20) * scale
        return dict(book=np.empty((max(nb // 256, 1024), NCOL["book"]), np.int64),
                    trade=np.empty((max(nb // 1024, 256), NCOL["trade"]), np.int64),
                    reset=np.empty((max(nb // 4096, 64), NCOL["reset"]), np.int64),
                    status=np.empty((max(nb // 4096, 64), NCOL["status"]), np.int64),
                    snap=np.empty((max(nb // 256, 256), NCOL["snap"]), np.int64),
                    gap=np.empty((max(nb // 4096, 64), NCOL["gap"]), np.int64))

    _KEYS = (("book", 0), ("trade", 1), ("reset", 2), ("status", 3), ("snap", 4), ("gap", 5))

    def scan_buffer(self, buf, nano: bool = True, start: int = 0) -> int:
        """Scan buf[start:]; returns the offset of the first byte that belongs to an incomplete record.

        buf: uint8 numpy array (numba path) or bytes (pure-Python path). Gap/sequence state is only
        committed when the scan succeeds, so a retry with bigger outputs never double-counts.
        """
        if not _HAVE_NUMBA and not isinstance(buf, (bytes, bytearray)):
            buf = bytes(buf)
        scale = 1
        for _attempt in range(6):
            outs = self._alloc(buf.__len__() - start, scale)
            counts = np.zeros(NSTAT, dtype=np.int64)
            ls, hl, mc = self.last_seq.copy(), self.have_last.copy(), self.msg_counter
            pos, self.msg_counter = _scan(buf, start, nano, self.off, self.layout.version, self.sids, self.ports,
                                          counts, outs["book"], outs["trade"], outs["reset"], outs["status"],
                                          outs["snap"], outs["gap"], self.last_seq, self.have_last, self.msg_counter)
            if all(counts[i] <= outs[k].shape[0] for k, i in self._KEYS):
                for k, i in self._KEYS:
                    n = min(counts[i], outs[k].shape[0])
                    if n:
                        self._parts[k].append(outs[k][:n].copy())
                return pos
            self.last_seq, self.have_last, self.msg_counter = ls, hl, mc
            scale *= 8
        raise RuntimeError("could not size output buffers")

    def scan_file(self, path: str) -> int:
        """Stream a (possibly .zst) pcap; returns number of T46/T48 messages seen. Call ``result()`` afterwards."""
        carry = b""
        first = True
        nano = True
        for chunk in _read_chunks(path, self.chunk_bytes):
            if first:
                if len(chunk) < 24:
                    carry += chunk
                    continue
                nano = _sniff_pcap_magic(chunk[:4])
                chunk = chunk[24:]  # pcap global header
                first = False
            raw = carry + chunk
            buf = np.frombuffer(raw, dtype=np.uint8) if _HAVE_NUMBA else raw
            pos = self.scan_buffer(buf, nano)
            carry = raw[pos:]
            if len(carry) > (1 << 26):
                raise RuntimeError("record too large; stream out of sync?")
        if carry:
            print(f"[extract] warning: {len(carry)} trailing bytes ignored", file=sys.stderr)
        return self.msg_counter

    def result(self) -> Extraction:
        dropped = 0
        arrs = {}
        for k in NCOL:
            parts = self._parts[k]
            arrs[k] = np.concatenate(parts) if parts else np.empty((0, NCOL[k]), np.int64)
        return Extraction(arrs["book"], arrs["trade"], arrs["reset"], arrs["status"], arrs["snap"], arrs["gap"], dropped)


def scan_file(path: str, sids=(), ports=(), layout: Optional[Layout] = None, chunk_bytes=1 << 24) -> Extraction:
    sc = Scanner(sids=sids, ports=ports, layout=layout, chunk_bytes=chunk_bytes)
    sc.scan_file(path)
    return sc.result()
