"""Network headers are big-endian on the wire (Ethernet / IPv4 / UDP); the SBE payload is little-endian.

Why this file exists: on 2026-12-05 the first inventory of a real Globex pcap on the lab VM printed
``"channels": {}``. The kernels read the UDP destination port little-endian, and so did the synthetic
encoder (``struct.pack("<HHHH", ...)``), so every synthetic test passed while real packets got byte-swapped
ports (14312 -> 59447). The frames below are built by hand, independent of ``synth.udp_frame``, from the
layout of a real captured packet (dst 01:00:5e:00:1f:08, src e4:78:76:c2:17:e3, IP 45 .. 3d 11 .., UDP 37ed).

Run: pytest tests/test_network_byte_order.py -v
"""
import struct

from src.mdp3 import extract as ex
from src.mdp3 import synth as S
from src.mdp3.schema import Action as A, EntryType as E, TradingStatus as ST

SID, PORT, T0 = 5002, 14310, 1_738_656_000_000_000_000  # 2025-02-04 02:40 UTC-ish


def real_frame(payload: bytes, dport: int, sport: int = 14310) -> bytes:
    """Ethernet + IPv4 + UDP exactly as captured: every multi-byte header field big-endian."""
    eth = bytes.fromhex("01005e001f08") + bytes.fromhex("e47876c217e3") + b"\x08\x00"
    ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + 8 + len(payload), 0x5DE8, 0x4000, 61, 17, 0,
                     bytes([205, 209, 221, 74]), bytes([224, 0, 31, 8]))
    udp = struct.pack(">HHHH", sport, dport, 8 + len(payload), 0)
    return eth + ip + udp + payload


def _bid(t, px, size, rpt_seq):
    return S.t46(t, 0x80, [dict(px=S.price(px), size=size, sid=SID, rpt_seq=rpt_seq, n_orders=1, level=1,
                                action=A.NEW, etype=E.BID)])


def _records(with_reset: bool):
    recs = []
    t = T0
    if with_reset:
        recs.append((t, real_frame(S.mdp_packet(1, t, [S.t4(t, 0x20, [310]), S.t30(t, SID, ST.READY)]), dport=PORT)))
        t += 1_000_000
    recs.append((t, real_frame(S.mdp_packet(2, t, [_bid(t, 6000.0, 10, 1)]), dport=PORT)))
    t += 1_000_000
    # other channel: the low byte of 14382 is above 14310's, so a little-endian reader puts it *below*
    recs.append((t, real_frame(S.mdp_packet(1, t, [_bid(t, 1.0, 1, 1)]), dport=14382)))
    return recs


def test_udp_header_is_big_endian_in_synth():
    frame = S.udp_frame(b"\x00" * 12, sport=4000, dport=PORT)
    assert frame[34:42] == struct.pack(">HHHH", 4000, PORT, 20, 0)


def test_hand_built_headers_inventory(tmp_path):
    p = tmp_path / "dc3-glbx-a-20250203T150000.pcap"
    p.write_bytes(S.pcap_bytes(_records(with_reset=True)))
    inv = ex.inventory_file(str(p))
    assert inv["packets"] == 3 and inv["other_ports"] == {}
    assert {k: v["port"] for k, v in inv["channels"].items()} == {"310": 14310, "382": 14382}
    assert inv["channels"]["310"]["packets"] == 2 and inv["channels"]["382"]["packets"] == 1
    assert _accounted(inv) == inv["packets"]


def _accounted(inv):
    return sum(v["packets"] for v in inv["channels"].values()) + sum(inv["other_ports"].values())


def test_inventory_reports_ports_outside_the_mdp_range(tmp_path):
    """Regression (2026-12-05): other_ports came out as {} because the port indices were zipped with the wrong
    counts, so 97 stray packets (UDP ports 67 and 10004) vanished from the inventory of a real file."""
    stray_t = T0 + 3_000_000
    recs = _records(with_reset=False) + [(stray_t, real_frame(S.mdp_packet(1, stray_t, []), dport=67))]
    p = tmp_path / "y.pcap"
    p.write_bytes(S.pcap_bytes(recs))
    inv = ex.inventory_file(str(p))
    assert inv["packets"] == 3
    assert inv["other_ports"] == {67: 1}
    assert len(inv["channels"]) == 2 and _accounted(inv) == inv["packets"]


def test_hand_built_headers_extract(tmp_path):
    p = tmp_path / "x.pcap"
    p.write_bytes(S.pcap_bytes(_records(with_reset=True)))
    res = ex.scan_file(str(p), sids=[SID], ports=[PORT], chunk_bytes=1 << 20)
    assert res.summary()["dropped"] == 0
    assert len(res.reset) == 1 and res.reset[0, 1] == PORT and res.reset[0, 4] == 310
    assert len(res.book) == 1 and res.book[0, 7] == SID and res.book[0, 9] == 10  # the 14382 packet is filtered out
