"""Round-trip: synthetic encoder -> pcap bytes -> numba/python scanner -> arrays.

Run: pytest tests/test_extract_roundtrip.py -v
"""
import numpy as np
import pytest

from src.mdp3 import extract as ex
from src.mdp3 import synth as S
from src.mdp3.schema import Action as A, EntryType as E, TradingStatus as ST

SID = 5002
PORT = 14310
T0 = 1_738_656_000_000_000_000  # 2025-02-04 02:40 UTC-ish


def _records():
    recs = []
    # 1) channel reset + status
    recs.append((T0 + 0, S.udp_frame(S.mdp_packet(1, T0, [S.t4(T0, 0x20, [310]), S.t30(T0, SID, ST.READY)]), dport=PORT)))
    # 2) full book: bid L1/L2, ask L1
    recs.append((T0 + 1_000_000, S.udp_frame(S.mdp_packet(2, T0 + 1_000_000, [S.t46(T0 + 1_000_000, 0x80, [
        dict(px=S.price(6000.00), size=10, sid=SID, rpt_seq=1, n_orders=3, level=1, action=A.NEW, etype=E.BID),
        dict(px=S.price(6000.25), size=8, sid=SID, rpt_seq=1, n_orders=2, level=1, action=A.NEW, etype=E.OFFER),
        dict(px=S.price(5999.75), size=5, sid=SID, rpt_seq=1, n_orders=1, level=2, action=A.NEW, etype=E.BID),
    ])]), dport=PORT)))
    # 3) other channel (port) and other sid: must be filtered
    recs.append((T0 + 2_000_000, S.udp_frame(S.mdp_packet(3, T0 + 2_000_000, [S.t46(T0 + 2_000_000, 0, [
        dict(px=S.price(1.0), size=1, sid=SID, rpt_seq=99, level=1, action=A.NEW, etype=E.BID)])]), dport=14312)))
    recs.append((T0 + 2_500_000, S.udp_frame(S.mdp_packet(3, T0 + 2_500_000, [S.t46(T0 + 2_500_000, 0, [
        dict(px=S.price(1.0), size=1, sid=777, rpt_seq=1, level=1, action=A.NEW, etype=E.BID)])]), dport=PORT)))
    # 4) seq gap (3 missing on this port) + change
    recs.append((T0 + 3_000_000, S.udp_frame(S.mdp_packet(5, T0 + 3_000_000, [S.t46(T0 + 3_000_000, 0, [
        dict(px=S.price(6000.00), size=12, sid=SID, rpt_seq=2, n_orders=4, level=1, action=A.CHANGE, etype=E.BID)])]), dport=PORT)))
    # 5) trade (VLAN-tagged frame)
    recs.append((T0 + 4_000_000, S.udp_frame(S.mdp_packet(6, T0 + 4_000_000, [S.t48(T0 + 4_000_000, 0, [
        dict(px=S.price(6000.25), size=3, sid=SID, rpt_seq=3, n_orders=2, aggressor=1, entry_id=42)])]), dport=PORT, vlan=True)))
    # 6) delete best bid (price present, size 0)
    recs.append((T0 + 5_000_000, S.udp_frame(S.mdp_packet(7, T0 + 5_000_000, [S.t46(T0 + 5_000_000, 0, [
        dict(px=S.price(6000.00), size=0, sid=SID, rpt_seq=4, n_orders=0, level=1, action=A.DELETE, etype=E.BID)])]), dport=PORT)))
    # 7) snapshot with 2 entries
    recs.append((T0 + 6_000_000, S.udp_frame(S.mdp_packet(8, T0 + 6_000_000, [S.t52(7, SID, 10, T0 + 6_000_000, [
        dict(px=S.price(5999.75), size=5, n_orders=1, level=1, etype=E.BID),
        dict(px=S.price(6000.25), size=8, n_orders=2, level=1, etype=E.OFFER)])]), dport=PORT)))
    return recs


def _check(res: ex.Extraction):
    assert res.summary()["dropped"] == 0
    assert len(res.reset) == 1 and res.reset[0, 4] == 310 and res.reset[0, 1] == PORT
    assert len(res.status) == 1 and res.status[0, 4] == SID and res.status[0, 5] == ST.READY
    b = res.book
    assert len(b) == 5, len(b)
    assert list(b[:, 7].astype(int)) == [SID] * 5
    assert list(b[:, 13].astype(int)) == [A.NEW, A.NEW, A.NEW, A.CHANGE, A.DELETE]
    assert list(b[:, 14].astype(int)) == [E.BID, E.OFFER, E.BID, E.BID, E.BID]
    assert list(b[:, 12].astype(int)) == [1, 1, 2, 1, 1]
    assert list(b[:, 8]) == [S.price(6000.00), S.price(6000.25), S.price(5999.75), S.price(6000.00), S.price(6000.00)]
    assert list(b[:, 9]) == [10, 8, 5, 12, 0]
    assert list(b[:, 10]) == [1, 1, 1, 2, 4]
    assert list(b[:, 11]) == [3, 2, 1, 4, 0]
    # msg_id increments for every T46/T48 message that passes the port filter (other-sid ones included)
    assert b[0, 1] == b[1, 1] == b[2, 1] and b[3, 1] == b[2, 1] + 2  # other-sid T46 consumed one id
    assert res.trade[0, 1] == b[3, 1] + 1 and b[4, 1] == b[3, 1] + 2  # T48 sits between change and delete
    assert b[0, 3] == 2 and b[3, 3] == 5 and b[4, 3] == 7
    assert b[0, 5] == T0 + 1_000_000 and b[0, 4] == T0 + 1_000_000 and b[0, 6] == 0x80
    t = res.trade
    assert len(t) == 1 and t[0, 7] == SID and t[0, 8] == S.price(6000.25) and t[0, 9] == 3 and t[0, 10] == 3 and t[0, 12] == 1 and t[0, 13] == 42
    s = res.snap
    assert len(s) == 2 and s[0, 4] == SID and s[0, 5] == 10 and s[0, 3] == 7 and s[0, 7] == S.price(5999.75) and s[1, 11] == E.OFFER
    g = res.gap
    assert len(g) == 1 and g[0, 1] == PORT and g[0, 2] == 4 and g[0, 3] == 5 and g[0, 4] == 1  # seq 1,2,3,5 on this port


@pytest.mark.parametrize("chunk", [1 << 20, 37, 101])
def test_roundtrip_numba_or_python(tmp_path, chunk):
    p = tmp_path / "x.pcap"
    p.write_bytes(S.pcap_bytes(_records()))
    res = ex.scan_file(str(p), sids=[SID], ports=[PORT], chunk_bytes=chunk)
    _check(res)


def test_roundtrip_pure_python_kernel():
    """Same kernel executed as plain Python over bytes (the no-numba fallback path)."""
    raw = S.pcap_bytes(_records())[24:]
    sc = ex.Scanner(sids=[SID], ports=[PORT])
    counts = np.zeros(ex.NSTAT, dtype=np.int64)
    outs = sc._alloc(len(raw))
    pos, mid = ex._scan_kernel(raw, 0, True, sc.off, 13, sc.sids, sc.ports, counts, outs["book"], outs["trade"],
                               outs["reset"], outs["status"], outs["snap"], outs["gap"], sc.last_seq, sc.have_last, 0)
    assert pos == len(raw) and mid == 5  # 4 x T46 + 1 x T48 after the port filter
    res = ex.Extraction(*[outs[k][:counts[i]] for k, i in ex.Scanner._KEYS], 0)
    _check(res)


def test_no_filter_keeps_all_sids(tmp_path):
    p = tmp_path / "y.pcap"
    p.write_bytes(S.pcap_bytes(_records()))
    res = ex.scan_file(str(p), sids=[], ports=[], chunk_bytes=1 << 20)
    assert len(res.book) == 7  # 5 + the other-port row + the other-sid row
    assert len(res.trade) == 1 and len(res.status) == 1


def test_microsecond_pcap(tmp_path):
    recs = _records()[:2]
    p = tmp_path / "us.pcap"
    p.write_bytes(S.pcap_bytes(recs, nano=False))
    res = ex.scan_file(str(p), sids=[SID], ports=[PORT])
    assert res.book[0, 0] == T0 + 1_000_000
