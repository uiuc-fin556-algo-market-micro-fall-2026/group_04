"""Synthetic MDP 3.0 / pcap encoder for tests and demos.

Encodes with the *same* layout constants the decoder uses (schema.flat_offsets), so a round-trip
test proves the two agree with each other and with templates_FixBinary.xml v13 (tested separately in
tests/test_schema_layout.py). Real captures are the final arbiter; this exists so the book logic can
be exercised deterministically without 1 GB files.

Wire facts encoded here (v13):
  * PRICE9 / PRICENULL9 = int64 mantissa, exponent constant -9 (8 bytes on the wire)
  * groupSize   = blockLength u16 + numInGroup u8            (3-byte group header)
  * groupSize8Byte = blockLength u16 @0 + numInGroup u8 @7   (8-byte header; second group of T46/T48)
  * T48 has no MDEntryType on the wire (constant '2'); its last field is MDTradeEntryID u32 @26
"""
from __future__ import annotations

import struct
from typing import Iterable, List, Sequence, Tuple

from .schema import SCHEMA_ID, SUPPORTED_VERSIONS, flat_offsets, load_layout

_L = load_layout()
_O = flat_offsets(_L)


def sbe_message(template_id: int, root: bytes, groups: Sequence[Tuple[int, List[bytes]]] = (),
                schema_id: int = SCHEMA_ID, version: int = _L.version, tail: bytes = b"") -> bytes:
    """One SBE message as MDP 3.0 puts it in a packet: a 2-byte size (the whole message, these two bytes
    included), the 8-byte header and the body. `tail`: bytes after the groups (the header of a second, empty
    group). They count towards the size: until 2026-12-06 they did not, so every synthetic message was 8
    bytes longer than its size field said and the scanner silently dropped the second message of a packet."""
    body = bytearray(root)
    for ent_bl, entries in groups:
        body += struct.pack("<HB", ent_bl, len(entries))
        for e in entries:
            assert len(e) == ent_bl, (len(e), ent_bl)
            body += e
    body += tail
    size = 2 + 8 + len(body)
    return struct.pack("<HHHHH", size, len(root), template_id, schema_id, version) + bytes(body)


def _root(bl: int, **fields) -> bytes:
    buf = bytearray(bl)
    for name, (off, fmt, val) in fields.items():
        struct.pack_into(fmt, buf, off, val)
    return bytes(buf)


def _pad(b: bytes, bl: int) -> bytes:
    return b + b"\x00" * (bl - len(b))


def t46(transact_time: int, match_event: int, entries: Iterable[dict]) -> bytes:
    """entries: dict(px, size, sid, rpt_seq, n_orders=None, level, action, etype, tradeable=0)."""
    g = _L.t_book.group
    o = g.offsets
    r = _L.t_book.root
    enc = []
    for e in entries:
        buf = bytearray(g.block_length)
        struct.pack_into("<q", buf, o["md_entry_px"], e["px"] if e["px"] is not None else (1 << 63) - 1)
        struct.pack_into("<i", buf, o["md_entry_size"], e["size"])
        struct.pack_into("<i", buf, o["security_id"], e["sid"])
        struct.pack_into("<I", buf, o["rpt_seq"], e["rpt_seq"])
        struct.pack_into("<i", buf, o["num_orders"], e.get("n_orders") if e.get("n_orders") is not None else (1 << 31) - 1)
        buf[o["md_price_level"]] = e["level"]
        buf[o["md_update_action"]] = e["action"]
        buf[o["md_entry_type"]] = e["etype"]
        enc.append(bytes(buf))
    root = _root(_L.t_book.block_length, tt=(r["transact_time"], "<Q", transact_time),
                 mei=(r["match_event_indicator"], "<B", match_event))
    msg = sbe_message(46, root, [(g.block_length, enc)],
                      # second group NoOrderIDEntries: 8-byte header (groupSize8Byte: blockLength u16), zero entries
                      tail=struct.pack("<H6B", 24, 0, 0, 0, 0, 0, 0))
    return msg


def t48(transact_time: int, match_event: int, entries: Iterable[dict]) -> bytes:
    """entries: dict(px, size, sid, rpt_seq, n_orders, aggressor=0, action=0, entry_id)."""
    g = _L.t_trade.group
    o = g.offsets
    r = _L.t_trade.root
    enc = []
    for e in entries:
        buf = bytearray(g.block_length)
        struct.pack_into("<q", buf, o["md_entry_px"], e["px"])
        struct.pack_into("<i", buf, o["md_entry_size"], e["size"])
        struct.pack_into("<i", buf, o["security_id"], e["sid"])
        struct.pack_into("<I", buf, o["rpt_seq"], e["rpt_seq"])
        struct.pack_into("<i", buf, o["num_orders"], e.get("n_orders", 1))
        buf[o["aggressor_side"]] = e.get("aggressor", 0)
        buf[o["md_update_action"]] = e.get("action", 0)
        struct.pack_into("<I", buf, 26, e.get("entry_id", 0) & 0xFFFFFFFF)  # MDTradeEntryID
        enc.append(bytes(buf))
    root = _root(_L.t_trade.block_length, tt=(r["transact_time"], "<Q", transact_time),
                 mei=(r["match_event_indicator"], "<B", match_event))
    return sbe_message(48, root, [(g.block_length, enc)], tail=struct.pack("<H6B", 16, 0, 0, 0, 0, 0, 0))


def t4(transact_time: int, match_event: int, appl_ids: Iterable[int]) -> bytes:
    g = _L.t_reset.group
    o = g.offsets
    enc = []
    for a in appl_ids:
        buf = bytearray(g.block_length)
        struct.pack_into("<h", buf, o["appl_id"], a)
        enc.append(bytes(buf))
    root = _root(_L.t_reset.block_length, tt=(_L.t_reset.root["transact_time"], "<Q", transact_time),
                 mei=(_L.t_reset.root["match_event_indicator"], "<B", match_event))
    return sbe_message(4, root, [(g.block_length, enc)])


def t30(transact_time: int, sid: int, status: int, match_event: int = 0) -> bytes:
    r = _L.t_status.root
    root = _root(_L.t_status.block_length, tt=(r["transact_time"], "<Q", transact_time),
                 sid=(r["security_id"], "<i", sid),
                 mei=(r["match_event_indicator"], "<B", match_event),
                 st=(r["security_trading_status"], "<B", status))
    return sbe_message(30, root)


def t52(last_seq: int, sid: int, rpt_seq: int, transact_time: int, entries: Iterable[dict]) -> bytes:
    """entries: dict(px, size, n_orders, level, etype)."""
    g = _L.t_snapshot.group
    o = g.offsets
    enc = []
    for e in entries:
        buf = bytearray(g.block_length)
        struct.pack_into("<q", buf, o["md_entry_px"], e["px"])
        struct.pack_into("<i", buf, o["md_entry_size"], e["size"])
        struct.pack_into("<i", buf, o["num_orders"], e.get("n_orders", (1 << 31) - 1))
        buf[o["md_price_level"]] = e["level"]
        buf[o["md_entry_type"]] = e["etype"]
        enc.append(bytes(buf))
    r = _L.t_snapshot.root
    root = bytearray(_L.t_snapshot.block_length)
    struct.pack_into("<I", root, r["last_msg_seq_num_processed"], last_seq)
    struct.pack_into("<I", root, r["tot_num_reports"], 1)
    struct.pack_into("<i", root, r["security_id"], sid)
    struct.pack_into("<I", root, r["rpt_seq"], rpt_seq)
    struct.pack_into("<Q", root, r["transact_time"], transact_time)
    return sbe_message(52, bytes(root), [(g.block_length, enc)])


def mdp_packet(seq: int, sending_time_ns: int, messages: Iterable[bytes]) -> bytes:
    return struct.pack("<IQ", seq, sending_time_ns) + b"".join(messages)


def udp_frame(payload: bytes, sport: int = 4000, dport: int = 14310, vlan: bool = False) -> bytes:
    eth = b"\x01\x00\x5e\x00\x1f\x03" + b"\x00\x11\x22\x33\x44\x55"
    if vlan:
        eth += b"\x81\x00" + b"\x00\x64" + b"\x08\x00"
    else:
        eth += b"\x08\x00"
    ip_len = 20 + 8 + len(payload)
    # IPv4 and UDP headers are big-endian on the wire; only the SBE payload inside is little-endian
    ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, ip_len, 0, 0x4000, 64, 17, 0, bytes([10, 0, 0, 1]), bytes([224, 0, 31, 3]))
    udp = struct.pack(">HHHH", sport, dport, 8 + len(payload), 0)
    return eth + ip + udp + payload


def pcap_bytes(records: Sequence[Tuple[int, bytes]], nano: bool = True) -> bytes:
    magic = 0xA1B23C4D if nano else 0xA1B2C3D4
    out = bytearray(struct.pack("<IHHiIII", magic, 2, 4, 0, 0, 262144, 1))
    for ts_ns, frame in records:
        sec, rem = divmod(int(ts_ns), 1_000_000_000)
        frac = rem if nano else rem // 1000
        out += struct.pack("<IIII", sec, frac, len(frame), len(frame)) + frame
    return bytes(out)


def price(x: float) -> int:
    """6,000.25 -> 600,025,000,000,000, the way the real feed carries it: a mantissa in 1e-9 of the display unit
    (0.01 index points for ES), measured on 2026-12-06. A tick of 0.25 is 25,000,000,000; the encoder used to
    write 1e9 a point, the same wrong assumption as the decoder-side scale, so no test could see it."""
    return int(round(x * 1e11))
