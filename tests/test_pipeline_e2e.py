"""End-to-end on synthetic pcaps: extract_file -> build_buckets -> Parquet; inventory.

Run: pytest tests/test_pipeline_e2e.py -v
"""
import json
import os

import numpy as np
import pandas as pd
import pytest

from src.mdp3 import synth as S
from src.mdp3.schema import Action as A, EntryType as E
from src.mdp3.extract import inventory_file
from src.pipeline.extract_file import extract_one
from src.pipeline.build_buckets import build

SID, PORT = 5002, 14310
T0 = int(pd.Timestamp("2025-02-03T21:00:00Z").value)  # inside the Globex maintenance window of a winter day
P = S.price


def _e(px, sz, rpt, lvl, act, et, n=1):
    return dict(px=None if px is None else P(px), size=sz, sid=SID, rpt_seq=rpt, n_orders=n, level=lvl, action=act, etype=et)


def _write(tmp_path):
    # file A (21:00 UTC): channel reset at 23:00 UTC then the full re-send and two increments
    t = [int(pd.Timestamp("2025-02-03T23:00:00Z").value) + i * 60 * 10**9 for i in range(6)]
    recs_a = [
        (t[0], S.udp_frame(S.mdp_packet(1, t[0], [S.t4(t[0], 0x20, [310])]), dport=PORT)),
        (t[1], S.udp_frame(S.mdp_packet(2, t[1], [S.t46(t[1], 0xA0, [_e(6000.00, 10, 1, 1, A.NEW, E.BID, 3), _e(6000.25, 8, 1, 1, A.NEW, E.OFFER, 2)])]), dport=PORT)),
        (t[2], S.udp_frame(S.mdp_packet(3, t[2], [S.t46(t[2], 0x80, [_e(6000.00, 12, 2, 1, A.CHANGE, E.BID, 4)])]), dport=PORT)),
        (t[3], S.udp_frame(S.mdp_packet(4, t[3], [S.t46(t[3], 0x80, [_e(6000.00, 0, 3, 1, A.DELETE, E.BID, 0), _e(5999.75, 20, 3, 1, A.NEW, E.BID, 5)])]), dport=PORT)),
        (t[4], S.udp_frame(S.mdp_packet(5, t[4], [S.t48(t[4], 0, [dict(px=P(6000.25), size=7, sid=SID, rpt_seq=4, n_orders=2, aggressor=1)])]), dport=PORT)),
        (t[4], S.udp_frame(S.mdp_packet(1, t[4], [S.t46(t[4], 0x80, [dict(px=P(95.95), size=1, sid=254041, rpt_seq=1, level=1, action=0, etype=48)])]), dport=14312)),
    ]
    a = tmp_path / "dc3-glbx-a-20250203T210000.pcap"
    a.write_bytes(S.pcap_bytes(recs_a))
    # file B (23:50 UTC, next day's session): one more increment spilling into the next bucket
    tb = t[5] + 4 * 60 * 10**9  # 23:05 -> no: keep inside file B's window (23:50-23:59) -> use t[5]
    recs_b = [(t[5] + 30 * 10**9, S.udp_frame(S.mdp_packet(1, t[5], [S.t46(t[5], 0x80, [_e(5999.75, 25, 5, 1, A.CHANGE, E.BID, 6)])]), dport=PORT))]
    b = tmp_path / "dc3-glbx-a-20250203T235000.pcap"
    b.write_bytes(S.pcap_bytes(recs_b))
    return a, b, t


def test_extract_build_parquet(tmp_path):
    a, b, t = _write(tmp_path)
    out = tmp_path / "entries"
    ma = extract_one(str(a), str(out), [SID], [PORT])
    mb = extract_one(str(b), str(out), [SID], [PORT])
    assert ma["book"] == 5 and ma["trade"] == 1 and ma["reset"] == 1 and ma["numba"] in (True, False)
    assert mb["book"] == 1
    with np.load(out / "dc3-glbx-a-20250203T210000.npz") as z:
        assert z["book"].shape == (5, 15) and list(z["sids"]) == [SID]
    meta = json.loads((out / "dc3-glbx-a-20250203T210000.json").read_text(encoding="utf-8"))
    assert meta["columns"]["book"][7] == "sid"
    pq = tmp_path / "buckets" / "ESH5_20250203.parquet"
    # bootstrap="reset": this stream carries a ChannelReset4, so the marker-based rules apply (learn is the default)
    cov = build([str(out / "dc3-glbx-a-20250203T210000.npz"), str(out / "dc3-glbx-a-20250203T235000.npz")], SID, "ESH5", 0.25, str(pq),
                bootstrap="reset")
    assert cov["events"] == 4 and cov["gaps"] == 0 and cov["resets"] == 1  # 3 T46 in file A + 1 in file B
    df = pd.read_parquet(pq)
    assert {"symbol", "security_id", "bucket_start_utc", "spread_ticks", "spread_bp", "depth1_bid", "imbalance1", "rv_bp", "volume", "trades", "coverage", "session_name"} <= set(df.columns)
    assert (df["symbol"] == "ESH5").all() and (df["security_id"] == SID).all() and df["tick"].iloc[0] == 0.25
    # 23:00 UTC bucket: reset at 23:00 (invalid until the re-send at 23:01), then spread 1 tick for 2 min, 2 ticks until 23:05
    row = df[df["bucket_start_utc"] == pd.Timestamp("2025-02-03T23:00:00Z")].iloc[0]
    assert row["n_events"] == 3 and abs(row["spread_ticks"] - (1 * 60 + 1 * 60 + 2 * 120) / 240) < 1e-9
    assert abs(row["coverage"] - 0.8) < 1e-12
    assert row["volume"] == 7 and row["trades"] == 1 and row["last_px"] == 6000.25
    assert row["session_name"] == "off" and bool(row["maintenance_halt"]) is False  # 23:00 UTC = 17:00 CST: reopen, not halt
    # buckets run from the first event's bucket to the last event's bucket (rounded up): here 23:00 and 23:05
    assert len(df) == 2
    nxt = df[df["bucket_start_utc"] == pd.Timestamp("2025-02-03T23:05:00Z")].iloc[0]
    assert nxt["n_events"] == 1 and nxt["spread_ticks"] == 2 and nxt["depth1_bid"] == 25 and nxt["coverage"] == 1.0


def test_inventory(tmp_path):
    a, b, t = _write(tmp_path)
    inv = inventory_file(str(a))
    assert inv["packets"] == 6 and inv["mdp_messages"] == 6
    assert set(inv["channels"]) == {"310", "312"} and inv["channels"]["310"]["packets"] == 5
    assert inv["templates"][46] == 4 and inv["templates"][48] == 1 and inv["templates"][4] == 1
    assert inv["schema_versions"] == {13: 6}


@pytest.mark.skipif(not os.environ.get("CME_TEMPLATES_XML"), reason="set CME_TEMPLATES_XML to the official templates XML")
def test_schema_xml_matches_embedded():
    from src.mdp3.schema import EMBEDDED_V13, flat_offsets, parse_schema_xml
    lay = parse_schema_xml(os.environ["CME_TEMPLATES_XML"])
    assert lay.version == EMBEDDED_V13.version == 13
    assert flat_offsets(lay) == flat_offsets(EMBEDDED_V13)
