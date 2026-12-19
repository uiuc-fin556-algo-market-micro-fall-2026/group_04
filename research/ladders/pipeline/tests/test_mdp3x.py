#!/usr/bin/env python3
"""End-to-end test of build/mdp3x on a synthetic pcap encoded independently from the C code.

The encoder below writes MDP 3.0 messages field by field following CME's schema layout
(offsets re-derived here from the schema XML, not from mdp3_layout.h), wraps them in
Ethernet/IPv4/UDP frames, and checks every value the extractor reports.

Run: python3 tests/test_mdp3x.py   (needs build/mdp3x and schema/templates_FixBinary.xml)
"""
import os
import struct
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "build", "mdp3x")
INT32_NULL = 2**31 - 1
NS = 1_738_595_000_000_000_000  # 2025-02-03 15:03:20 UTC


def px(v):
    return int(round(v * 1e9))


def sbe(template, block, groups=b""):
    """messageSize(2) + messageHeader(blockLength, templateId, schemaId=1, version=13) + body."""
    body = block + groups
    hdr = struct.pack("<HHHH", len(block), template, 1, 13)
    return struct.pack("<H", 2 + len(hdr) + len(body)) + hdr + body


def group(entries, block_len):
    out = struct.pack("<HB", block_len, len(entries))
    for e in entries:
        assert len(e) <= block_len
        out += e + b"\0" * (block_len - len(e))
    return out


def book46(transact, entries):
    block = struct.pack("<QB", transact, 0x80) + b"\0\0"           # 11 bytes
    ents = []
    for (p, size, sid, rpt, norders, level, action, etype) in entries:
        ents.append(struct.pack("<qiiIiBBc", px(p), size, sid, rpt, norders, level, action, etype)
                    + struct.pack("<i", INT32_NULL))                 # TradeableSize at 27
    order_group = struct.pack("<HxxxxxB", 24, 0)                    # groupSize8Byte, 0 entries
    return sbe(46, block, group(ents, 32) + order_group)


def trade48(transact, entries):
    block = struct.pack("<QB", transact, 0x81) + b"\0\0"
    ents = []
    for (p, size, sid, rpt, norders, aggressor, tradeid) in entries:
        ents.append(struct.pack("<qiiIiBBI", px(p), size, sid, rpt, norders, aggressor, 0, tradeid))
    return sbe(48, block, group(ents, 32) + struct.pack("<HxxxxxB", 16, 0))


def book46_mbo(transact, entries, orders, claim=None):
    """46 with order entries (OrderID, MDOrderPriority, MDDisplayQty, ReferenceID, OrderUpdateAction).
    claim overrides numInGroup of the order group (to build a group that overruns the message)."""
    block = struct.pack("<QB", transact, 0x80) + b"\0\0"
    ents = [struct.pack("<qiiIiBBc", px(p), size, sid, rpt, norders, level, action, etype) + struct.pack("<i", INT32_NULL)
            for (p, size, sid, rpt, norders, level, action, etype) in entries]
    og = struct.pack("<HxxxxxB", 24, len(orders) if claim is None else claim)
    for (oid, prio, qty, ref, act) in orders:
        og += struct.pack("<QQiBB", oid, prio, qty, ref, act) + b"\0\0"
    return sbe(46, block, group(ents, 32) + og)


def book47(transact, entries):
    block = struct.pack("<QB", transact, 0x80) + b"\0\0"
    ents = [struct.pack("<QQqiiBc", oid, prio, px(p) if p is not None else 2**63 - 1, qty, sid, act, side)
            for (oid, prio, p, qty, sid, act, side) in entries]
    return sbe(47, block, group(ents, 40))


def trade48_mbo(transact, entries, orders):
    block = struct.pack("<QB", transact, 0x81) + b"\0\0"
    ents = [struct.pack("<qiiIiBBI", px(p), size, sid, rpt, norders, aggressor, 0, tradeid)
            for (p, size, sid, rpt, norders, aggressor, tradeid) in entries]
    og = struct.pack("<HxxxxxB", 16, len(orders)) + b"".join(struct.pack("<Qi", oid, q) + b"\0" * 4 for oid, q in orders)
    return sbe(48, block, group(ents, 32) + og)


def reset4(transact, applid):
    return sbe(4, struct.pack("<QB", transact, 0x80), group([struct.pack("<h", applid)], 2))


def status30(transact, sid, status, event):
    block = struct.pack("<Q6s6siHBBBB", transact, b"ES", b"ES", sid, 20122, 0, status, 0, event)
    return sbe(30, block)


def snap52(sid, rpt, lastmsg, entries):
    block = bytearray(59)
    struct.pack_into("<IIiIQQHB", block, 0, lastmsg, 1, sid, rpt, NS - 5, NS - 6, 20122, 17)
    for off in (35, 43, 51):
        struct.pack_into("<q", block, off, 2**63 - 1)
    ents = [struct.pack("<qiib", px(p), size, norders, level) + b"\0\0\0\0" + etype
            for (p, size, norders, level, etype) in entries]
    return sbe(52, bytes(block), group(ents, 22))


def secdef54(sid, symbol, grp, asset, tick, upd):
    block = bytearray(224)
    struct.pack_into("<B", block, 5, ord("A"))
    struct.pack_into("<Q", block, 6, upd)
    struct.pack_into("<h", block, 15, 382)
    block[23:29] = grp.ljust(6, b"\0")
    block[29:35] = asset.ljust(6, b"\0")
    block[35:55] = symbol.ljust(20, b"\0")
    struct.pack_into("<i", block, 55, sid)
    block[59:65] = b"FUT\0\0\0"
    struct.pack_into("<HB", block, 71, 2025, 3)
    block[76:79] = b"USD"
    struct.pack_into("<q", block, 91, px(tick))
    struct.pack_into("<q", block, 99, px(1.0))
    groups = b"".join(group([], bl) for bl in (9, 4, 4, 5))
    return sbe(54, bytes(block), groups)


def mdp(seq, msgs):
    return struct.pack("<IQ", seq, NS) + b"".join(msgs)


def frame(dport, payload, vlan=False, frag=False, proto=17):
    udp = struct.pack(">HHHH", 31000, dport, 8 + len(payload), 0) + payload
    ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 1, 0x2000 if frag else 0, 64, proto, 0,
                     bytes([10, 0, 0, 1]), bytes([224, 0, 31, 1])) + udp
    eth = b"\x01\x00\x5e\x00\x1f\x01" + b"\x02" * 6
    if vlan:
        eth += struct.pack(">HHH", 0x8100, 100, 0x0800)
    else:
        eth += struct.pack(">H", 0x0800)
    return eth + ip


def pcap(frames, ns=True):
    out = struct.pack("<IHHiIII", 0xa1b23c4d if ns else 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1)
    for i, f in enumerate(frames):
        t = NS + i * 1000
        sec, frac = divmod(t, 10**9)
        if not ns:
            frac //= 1000
        out += struct.pack("<IIII", sec, frac, len(f), len(f)) + f
    return out


def build():
    frames = [
        frame(14310, mdp(1, [book46(NS - 100, [
            (6000.25, 10, 5002, 1, 3, 1, 0, b"0"),
            (6000.50, 7, 5002, 2, 2, 1, 0, b"1"),
            (6000.00, 4, 9999, 1, 1, 1, 0, b"0")])])),
        frame(14310, mdp(2, [trade48(NS - 50, [(6000.50, 2, 5002, 3, 2, 1, 777)]), reset4(NS - 40, 310)]), vlan=True),
        frame(14310, mdp(4, [book46(NS - 30, [(6000.25, 0, 5002, 4, 0, 1, 2, b"0")])])),   # gap: 3 missing
        frame(14382, mdp(10, [secdef54(77, b"CLH5", b"CL", b"CL", 0.01, 123456789)])),
        frame(14382, mdp(11, [secdef54(77, b"CLH5", b"CL", b"CL", 0.01, 123456789)])),      # duplicate secdef
        frame(14310, mdp(5, [book46(NS, [(1.0, 1, 5002, 9, 1, 1, 0, b"0")])]), frag=True),  # fragment: skipped
        frame(14310, b"\0" * 40, proto=6),                                                  # TCP: skipped
        frame(14310, mdp(6, [b"\xff\x7f" + b"\0" * 20])),                                   # bad messageSize
        frame(14310, mdp(7, [snap52(5002, 5, 6, [(6000.25, 6, 2, 1, b"0"), (6000.75, 9, 3, 2, b"1")])])),
        frame(14310, mdp(8, [status30(NS - 10, 5002, 17, 0)])),
    ]
    return frames


def run(args, data):
    p = subprocess.run([BIN] + args, input=data, capture_output=True)
    if p.returncode:
        sys.exit(f"mdp3x {args} failed: {p.stderr.decode()}")
    return p.stdout.decode(), p.stderr.decode()


def check(cond, msg):
    if not cond:
        sys.exit("FAIL: " + msg)
    print("ok  ", msg)


def main():
    frames = build()
    data = pcap(frames)

    # ---- discover ----
    out, _ = run(["discover"], data)
    rows = [l.split("\t") for l in out.strip().split("\n")]
    P = {r[1]: r for r in rows if r[0] == "P"}
    S = {r[2]: r for r in rows if r[0] == "S"}
    D = [r for r in rows if r[0] == "D"]
    F = dict(kv.split("=") for kv in [r for r in rows if r[0] == "F"][0][1:])
    check(F["records"] == "10" and F["ts"] == "ns" and F["linktype"] == "1", "pcap header and record count")
    check(F["frags"] == "1" and F["non_udp"] == "1", "fragment and TCP frames skipped")
    check(F["malformed"] == "1", "bad messageSize counted as malformed")
    check(P["14310"][2] == "6", "6 MDP packets on port 14310 (seq 1,2,4,6,7,8; VLAN frame included)")
    check(P["14310"][5] == "2" and P["14310"][6] == "2", "two sequence gaps on 14310 (3 and 5 missing)")
    check(P["14310"][8] == "1", "one ChannelReset4 on 14310")
    check(S["5002"][3] == "3" and S["5002"][4] == "3" and S["5002"][6] == "1", "SID 5002: 3 book entries, 1 trade")
    check(S["5002"][7] == "2" and abs(float(S["5002"][9]) - 6000.5) < 1e-9, "SID 5002: volume 2, last trade 6000.5")
    check(S["5002"][8] == "2", "SID 5002: 2 snapshot entries")
    check(S["9999"][3] == "1", "SID 9999: 1 book entry")
    check(len(D) == 1 and D[0][3] == "77" and D[0][4] == "CLH5" and D[0][5] == "CL", "secdef parsed once (dedup)")
    check(D[0][8] == "202503" and abs(float(D[0][9]) - 0.01) < 1e-12 and D[0][11] == "USD", "secdef maturity/tick/ccy")

    # ---- extract ----
    with tempfile.TemporaryDirectory() as tmp:
        sids = os.path.join(tmp, "sids.txt")
        open(sids, "w").write("5002\n")
        prefix = os.path.join(tmp, "x")
        run(["extract", "--sids", sids, "--ports", "14310", "--out", prefix], data)
        book = open(prefix + ".book.bin", "rb").read()
        trade = open(prefix + ".trade.bin", "rb").read()
        snap = open(prefix + ".snap.bin", "rb").read()
        evt = open(prefix + ".evt.tsv").read().strip().split("\n")
        BOOK = struct.Struct("<QQqIiIiiHBBcB6x")
        TRADE = struct.Struct("<QQqIiIiiIHBBB3x")
        SNAP = struct.Struct("<QQqIiIIiiHbcB3x")
        check(BOOK.size == TRADE.size == SNAP.size == 56, "record size 56 bytes")
        b = [BOOK.unpack_from(book, i) for i in range(0, len(book), 56)]
        check(len(b) == 3, "3 book records for SID 5002 (SID 9999 filtered out, fragment skipped)")
        check(b[0][2] == px(6000.25) and b[0][6] == 10 and b[0][7] == 3 and b[0][9] == 1 and b[0][10] == 0
              and b[0][11] == b"0", "book[0]: bid 6000.25 x10, 3 orders, level 1, New")
        check(b[1][11] == b"1" and b[1][2] == px(6000.50) and b[1][5] == 2, "book[1]: offer 6000.50, rptseq 2")
        check(b[2][10] == 2 and b[2][3] == 4 and b[2][1] == NS - 30, "book[2]: Delete, msgseq 4, transact time")
        t = [TRADE.unpack_from(trade, i) for i in range(0, len(trade), 56)]
        check(len(t) == 1 and t[0][2] == px(6000.5) and t[0][6] == 2 and t[0][8] == 777 and t[0][10] == 1,
              "trade: 6000.50 x2, trade id 777, aggressor buy")
        s = [SNAP.unpack_from(snap, i) for i in range(0, len(snap), 56)]
        check(len(s) == 2 and s[1][2] == px(6000.75) and s[1][10] == 2 and s[1][11] == b"1" and s[0][6] == 6,
              "snapshot: 2 entries, level-2 offer 6000.75, LastMsgSeqNumProcessed 6")
        kinds = [e.split("\t")[0] for e in evt]
        check(kinds.count("R") == 1 and kinds.count("G") == 2 and kinds.count("S") == 1, "events: reset, 2 gaps, status")
        gaps = [e.split("\t")[3:5] for e in evt if e.startswith("G")]
        check(gaps == [["3", "4"], ["5", "6"]], "gap events: expected 3 got 4, expected 5 got 6")
        check(not any(e.startswith("P\t14382") for e in evt), "port filter: 14382 not decoded in extract")

    # ---- microsecond pcap and a stream cut mid-record ----
    us = pcap(frames, ns=False)
    out, _ = run(["discover"], us)
    F = dict(kv.split("=") for kv in [l.split("\t") for l in out.strip().split("\n") if l.startswith("F")][0][1:])
    check(F["ts"] == "us" and F["first_ns"] == str(NS), "microsecond pcap timestamps scaled to ns")
    out, _ = run(["discover"], data[:-7])
    F = dict(kv.split("=") for kv in [l.split("\t") for l in out.strip().split("\n") if l.startswith("F")][0][1:])
    check(F["records"] == "9" and F["truncated"] == "1", "stream cut mid-record: stops cleanly")

    # ---- input trickled through a pipe in odd-sized slices (exercises short read(2) returns) ----
    whole, _ = run(["discover"], data)
    p = subprocess.Popen([BIN, "discover"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    for i in range(0, len(data), 13):
        p.stdin.write(data[i:i + 13])
        p.stdin.flush()
        time.sleep(0.0005)
    p.stdin.close()
    trickled = p.stdout.read().decode()
    p.wait()
    check(p.returncode == 0 and trickled == whole, "13-byte trickled pipe input gives identical output")

    # ---- pack / unpack round trip (crosses the 65536-record block boundary) ----
    import random
    rnd = random.Random(7)
    REC = struct.Struct("<QQqIiIiiHBBcB6x")
    sids = [5002, 4916, 42004113, -5, 2**31 - 1]
    t, recs = NS, []
    for i in range(70001):
        t += rnd.randrange(0, 5_000_000)
        recs.append(REC.pack(t, t - rnd.randrange(0, 10**6), rnd.randrange(-2**62, 2**62), i * 3 + 1,
                             rnd.choice(sids), rnd.randrange(0, 2**32), rnd.randrange(-2**31, 2**31),
                             rnd.randrange(0, 999), 14310, rnd.randrange(1, 11), rnd.randrange(0, 7),
                             rnd.choice([b"0", b"1", b"E", b"F"]), rnd.randrange(0, 256)))
    raw = b"".join(recs)
    packed = subprocess.run([BIN, "pack"], input=raw, capture_output=True).stdout
    back = subprocess.run([BIN, "unpack"], input=packed, capture_output=True).stdout
    check(back == raw and len(packed) == len(raw) + 16, "pack/unpack round trip, 70001 records in 2 blocks")
    check(subprocess.run([BIN, "pack"], input=b"", capture_output=True).stdout == b"", "pack of empty input is empty")
    bad = subprocess.run([BIN, "pack"], input=raw[:-1], capture_output=True)
    check(bad.returncode != 0, "pack rejects a partial record")
    bad = subprocess.run([BIN, "unpack"], input=packed[:-1], capture_output=True)
    check(bad.returncode != 0, "unpack rejects a truncated block")
    # ---- market by order: order entries of 46, 47 and 48 ----
    U64N = 2**64 - 1
    mframes = [
        frame(14310, mdp(20, [book46_mbo(NS - 9, [
            (6000.25, 12, 5002, 11, 4, 1, 1, b"0"),
            (6001.00, 2, 9999, 5, 1, 1, 0, b"1"),
            (6000.50, 9, 5002, 12, 3, 1, 1, b"1")],
            [(1001, 501, 5, 1, 0), (1002, 502, 3, 3, 1), (1003, 503, 2, 2, 0), (1004, 504, 1, 255, 0),
             (1005, 505, 1, 0, 0)])])),
        frame(14310, mdp(21, [book47(NS - 8, [
            (2001, 601, 5990.00, 7, 5002, 0, b"0"), (2002, 602, 5000.0, 1, 9999, 0, b"0"),
            (2003, U64N, 6010.00, INT32_NULL, 5002, 2, b"1")])])),
        frame(14310, mdp(22, [trade48_mbo(NS - 7, [(6000.50, 3, 5002, 13, 2, 1, 888)], [(1002, 3), (3001, 3)]),
                              trade48_mbo(NS - 6, [(6000.50, 1, 5002, 14, 2, 2, 889), (1.0, 1, 9999, 6, 2, 2, 890)],
                                          [(1001, 1)]),
                              trade48_mbo(NS - 5, [(1.0, 1, 9999, 7, 2, 2, 891)], [(4001, 1)])])),
        frame(14310, mdp(23, [book46_mbo(NS - 4, [(6000.25, 11, 5002, 15, 3, 1, 1, b"0")],
                                         [(1001, 501, 4, 1, 1)], claim=5)])),
    ]
    mdata = pcap(mframes)
    MBO = struct.Struct("<QQqIiIiQQHBBcBBB")
    check(MBO.size == 64, "MBO record size 64 bytes")
    with tempfile.TemporaryDirectory() as tmp:
        sids = os.path.join(tmp, "sids.txt")
        open(sids, "w").write("5002\n")
        pa, pb, pc = (os.path.join(tmp, k) for k in "abc")
        _, err = run(["extract", "--sids", sids, "--out", pa], mdata)
        check(not os.path.exists(pa + ".mbo.bin"), "no .mbo.bin without --mbo")
        book_plain = open(pa + ".book.bin", "rb").read()
        _, err = run(["extract", "--sids", sids, "--mbo", "--out", pb], mdata)
        check(open(pb + ".book.bin", "rb").read() == book_plain, "--mbo leaves the book records unchanged")
        F = dict(kv.split("=") for kv in err.strip().split("\t")[1:])
        check(F["mbo"] == "7" and F["mbo_badref"] == "2" and F["mbo_badgrp"] == "1" and F["mbo_ambig_sid"] == "1"
              and F["mbo_tail"] == "0", "MBO counters: 7 records, 2 bad refs, 1 overrun group, 1 ambiguous trade")
        mb = open(pb + ".mbo.bin", "rb").read()
        m = [MBO.unpack_from(mb, i) for i in range(0, len(mb), 64)]
        check(len(m) == 7, "7 MBO records for SID 5002")
        # fields: ts transact px msgseq sid rptseq qty order_id priority port src action side mei ref flags
        check(m[0][2:] == (px(6000.25), 20, 5002, 11, 5, 1001, 501, 14310, 46, 0, b"0", 0x80, 1, 0),
              "46 order New: price, side, rptseq from referenced MBP entry 1")
        check(m[1][2] == px(6000.50) and m[1][5] == 12 and m[1][7] == 1002 and m[1][11] == 1 and m[1][12] == b"1"
              and m[1][14] == 3, "46 order Update via ReferenceID 3 (offer 6000.50)")
        check(m[1][1] == NS - 9, "46 order transact time")
        check(m[2][2:13] == (px(5990.00), 21, 5002, 0, 7, 2001, 601, 14310, 47, 0, b"0"), "47 order New, non-target skipped")
        check(m[3][2] == px(6010.00) and m[3][6] == INT32_NULL and m[3][8] == U64N and m[3][11] == 2 and m[3][12] == b"1",
              "47 order Delete with null qty and priority")
        check([r[7] for r in m[4:6]] == [1002, 3001] and all(r[2] == px(6000.50) and r[5] == 13 and r[6] == 3
              and r[10] == 48 and r[15] == 0 and r[14] == 1 for r in m[4:6]), "48 fills tied to the single trade entry")
        check(m[6][7] == 1001 and m[6][4] == 5002 and m[6][15] == 3 and m[6][2] == 2**63 - 1 and m[6][5] == 0
              and m[6][14] == 2 and m[6][6] == 1, "48 fill in a two-SID match: first target SID, flags 3, null price")
        _, err = run(["extract", "--sids", sids, "--mbo-only", "--out", pc], mdata)
        check(not os.path.exists(pc + ".book.bin") and not os.path.exists(pc + ".secdef.tsv")
              and os.path.exists(pc + ".evt.tsv"), "--mbo-only writes only .mbo.bin and .evt.tsv")
        check(open(pc + ".mbo.bin", "rb").read() == mb, "--mbo-only MBO records identical to --mbo")
        _, err = run(["extract", "--sids", sids, "--mbo", "--out", pa], data)
        check(os.path.getsize(pa + ".mbo.bin") == 0, "messages with empty order groups give no MBO records")

    rnd = random.Random(11)
    recs = []
    t = NS
    for i in range(70003):
        t += rnd.randrange(0, 3_000_000)
        recs.append(MBO.pack(t, t - rnd.randrange(0, 10**6), rnd.randrange(-2**62, 2**62), i, rnd.choice([5002, 4916, -5, 2**31 - 1]),
                             rnd.randrange(0, 2**32), rnd.randrange(-2**31, 2**31), rnd.randrange(0, 2**64),
                             rnd.choice([U64N, rnd.randrange(0, 2**64)]), 14310, rnd.choice([46, 47, 48]),
                             rnd.randrange(0, 3), rnd.choice([b"0", b"1", b"\0"]), rnd.randrange(0, 256),
                             rnd.randrange(0, 256), rnd.randrange(0, 4)))
    raw64 = b"".join(recs)
    packed = subprocess.run([BIN, "pack", "--rec", "64"], input=raw64, capture_output=True).stdout
    check(packed[:4] == b"YYP2" and len(packed) == len(raw64) + 16, "pack --rec 64 writes YYP2 blocks")
    back = subprocess.run([BIN, "unpack"], input=packed, capture_output=True).stdout
    check(back == raw64, "64-byte pack/unpack round trip, 70003 records in 2 blocks")
    check(subprocess.run([BIN, "pack", "--rec", "64"], input=raw64[:-8], capture_output=True).returncode != 0,
          "pack --rec 64 rejects a partial record")
    check(subprocess.run([BIN, "pack", "--rec", "60"], input=raw64, capture_output=True).returncode != 0,
          "pack rejects an unknown record size")
    print("all tests passed")


if __name__ == "__main__":
    main()
