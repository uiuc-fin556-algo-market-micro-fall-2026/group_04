"""CME MDP 3.0 (SBE, schema id=1) template layouts, derived from the official templates XML.

Why: CME bumps schema versions; hard-coded offsets silently break. We parse the XML when it is
available (the VM has it at /student_work/jiafeng4/templates_FixBinary.xml; the FTP path is in
``download_schema``) and fall back to the embedded v13 constants otherwise. ``tests/test_schema_layout.py``
asserts the embedded constants equal the XML-derived ones for v13, so the fallback is never a guess.

Field identity is by FIX tag (``id`` attribute), not by name, so renames across versions do not matter.
Only the templates this project needs are described:

* 4  ChannelReset4              (book + statistics reset for one channel = ApplID)
* 30 SecurityStatus30           (per-instrument trading status: halt / ready / pre-open ...)
* 46 MDIncrementalRefreshBook46 (MBP increments, 10 levels, with order-id group we ignore)
* 48 MDIncrementalRefreshTradeSummary48 (trades aggregated by price)
* 52 SnapshotFullRefresh52      (MBP snapshot; only present if the recovery feed was captured)
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Dict, Optional

SCHEMA_ID = 1
SUPPORTED_VERSIONS = (13,)

# ---- FIX tags used as field identity -----------------------------------------
TAG = dict(
    transact_time=60, security_id=48, rpt_seq=83, md_entry_px=270, md_entry_size=271, num_orders=346,
    md_price_level=1023, md_update_action=279, md_entry_type=269, appl_id=1180, match_event_indicator=5799,
    last_msg_seq_num_processed=369, tot_num_reports=911, security_trading_status=326, aggressor_side=5797,
)

# ---- enum values on the wire (v13) -------------------------------------------
class Action:
    NEW, CHANGE, DELETE, DELETE_THRU, DELETE_FROM, OVERLAY = 0, 1, 2, 3, 4, 5


class EntryType:
    """MDEntryTypeBook chars."""
    BID, OFFER, IMPLIED_BID, IMPLIED_OFFER, BOOK_RESET = ord("0"), ord("1"), ord("E"), ord("F"), ord("J")


class TradeType:
    TRADE = ord("2")


class TradingStatus:
    HALT, CLOSE, READY, NOT_AVAILABLE, PRE_OPEN, PRE_CROSS, CROSS, POST_CLOSE = 2, 4, 17, 18, 21, 24, 25, 26


# CME uses positive sentinel nulls (templates_FixBinary.xml <types>): Int32NULL=2147483647,
# PRICENULL9=9223372036854775807, uInt32NULL=4294967295, uInt8NULL=255.
NULL32 = (1 << 31) - 1
NULL64 = (1 << 63) - 1
NULLU32 = (1 << 32) - 1
NULLU8 = 255
# Fallback only (bucket_metrics reads the scale from the data, metrics.raw_tick_size). The feed publishes a price as
# a mantissa in 1e-9 of the instrument's display unit, 0.01 index points for ES: 6,041.75 arrives as 604,175,000,000,000.
# Measured on the real feed on 2026-12-06; until then this constant was 1e9 ("PRICE9: nine implied decimals").
PRICE_SCALE = 1e11


@dataclass(frozen=True)
class GroupLayout:
    block_length: int
    offsets: Dict[str, int]  # key -> byte offset inside the repeating entry


@dataclass(frozen=True)
class TemplateLayout:
    template_id: int
    name: str
    block_length: int  # root block length (body starts right after the 8-byte SBE header)
    root: Dict[str, int]  # key -> offset inside the root block
    group: Optional[GroupLayout] = None


@dataclass(frozen=True)
class Layout:
    version: int
    t_reset: TemplateLayout
    t_status: TemplateLayout
    t_book: TemplateLayout
    t_trade: TemplateLayout
    t_snapshot: TemplateLayout
    source: str = "embedded"


# ---- embedded v13 constants (verified against templates_FixBinary.xml 2026-12-01) ----
EMBEDDED_V13 = Layout(
    version=13,
    source="embedded-v13",
    t_reset=TemplateLayout(4, "ChannelReset4", 9, {"transact_time": 0, "match_event_indicator": 8},
                           GroupLayout(2, {"appl_id": 0})),
    t_status=TemplateLayout(30, "SecurityStatus30", 30,
                            {"transact_time": 0, "security_id": 20, "match_event_indicator": 26, "security_trading_status": 27}),
    t_book=TemplateLayout(46, "MDIncrementalRefreshBook46", 11, {"transact_time": 0, "match_event_indicator": 8},
                          GroupLayout(32, {"md_entry_px": 0, "md_entry_size": 8, "security_id": 12, "rpt_seq": 16,
                                           "num_orders": 20, "md_price_level": 24, "md_update_action": 25, "md_entry_type": 26})),
    t_trade=TemplateLayout(48, "MDIncrementalRefreshTradeSummary48", 11, {"transact_time": 0, "match_event_indicator": 8},
                           GroupLayout(32, {"md_entry_px": 0, "md_entry_size": 8, "security_id": 12, "rpt_seq": 16,
                                            "num_orders": 20, "aggressor_side": 24, "md_update_action": 25})),  # MDEntryType is a wire constant '2'
    t_snapshot=TemplateLayout(52, "SnapshotFullRefresh52", 59,
                              {"last_msg_seq_num_processed": 0, "tot_num_reports": 4, "security_id": 8, "rpt_seq": 12,
                               "transact_time": 16, "match_event_indicator": -1},
                              GroupLayout(22, {"md_entry_px": 0, "md_entry_size": 8, "num_orders": 12,
                                               "md_price_level": 16, "md_entry_type": 21})),
)


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def _field_map(el) -> Dict[int, tuple]:
    out = {}
    for c in el:
        if _local(c.tag) == "field":
            out[int(c.get("id"))] = (c.get("offset"), c.get("name"), c.get("sinceVersion"))
    return out


def _off(fields: Dict[int, tuple], tag: int, what: str) -> int:
    if tag not in fields:
        raise ValueError(f"{what}: field tag {tag} missing from schema")
    off = fields[tag][0]
    if off is None:
        raise ValueError(f"{what}: field tag {tag} has no wire offset (constant field?)")
    return int(off)


def _template(messages: Dict[int, ET.Element], tid: int, root_tags: Dict[str, int], group_tags: Dict[str, int]) -> TemplateLayout:
    m = messages[tid]
    root = {k: _off(_field_map(m), t, f"template {tid} root") for k, t in root_tags.items()}
    gl = None
    if group_tags:
        groups = [c for c in m if _local(c.tag) == "group"]
        if not groups:
            raise ValueError(f"template {tid}: expected a repeating group")
        g = groups[0]
        gl = GroupLayout(int(g.get("blockLength")), {k: _off(_field_map(g), t, f"template {tid} group") for k, t in group_tags.items()})
    return TemplateLayout(tid, m.get("name"), int(m.get("blockLength")), root, gl)


def parse_schema_xml(path) -> Layout:
    """Derive the layouts we need from a CME templates XML (any namespace prefix)."""
    root = ET.parse(path).getroot()
    if int(root.get("id")) != SCHEMA_ID:
        raise ValueError(f"not an MDP 3.0 market-data schema (id={root.get('id')})")
    version = int(root.get("version"))
    messages = {int(m.get("id")): m for m in root if _local(m.tag) == "message"}
    T = TAG
    lay = Layout(
        version=version,
        source=str(path),
        t_reset=_template(messages, 4, {"transact_time": T["transact_time"], "match_event_indicator": T["match_event_indicator"]},
                          {"appl_id": T["appl_id"]}),
        t_status=_template(messages, 30, {"transact_time": T["transact_time"], "security_id": T["security_id"],
                                          "match_event_indicator": T["match_event_indicator"],
                                          "security_trading_status": T["security_trading_status"]}, {}),
        t_book=_template(messages, 46, {"transact_time": T["transact_time"], "match_event_indicator": T["match_event_indicator"]},
                         {"md_entry_px": T["md_entry_px"], "md_entry_size": T["md_entry_size"], "security_id": T["security_id"],
                          "rpt_seq": T["rpt_seq"], "num_orders": T["num_orders"], "md_price_level": T["md_price_level"],
                          "md_update_action": T["md_update_action"], "md_entry_type": T["md_entry_type"]}),
        t_trade=_template(messages, 48, {"transact_time": T["transact_time"], "match_event_indicator": T["match_event_indicator"]},
                          {"md_entry_px": T["md_entry_px"], "md_entry_size": T["md_entry_size"], "security_id": T["security_id"],
                           "rpt_seq": T["rpt_seq"], "num_orders": T["num_orders"], "aggressor_side": T["aggressor_side"],
                           "md_update_action": T["md_update_action"]}),
        t_snapshot=_template(messages, 52, {"last_msg_seq_num_processed": T["last_msg_seq_num_processed"],
                                            "tot_num_reports": T["tot_num_reports"], "security_id": T["security_id"],
                                            "rpt_seq": T["rpt_seq"], "transact_time": T["transact_time"]},
                             {"md_entry_px": T["md_entry_px"], "md_entry_size": T["md_entry_size"], "num_orders": T["num_orders"],
                              "md_price_level": T["md_price_level"], "md_entry_type": T["md_entry_type"]}),
    )
    if version not in SUPPORTED_VERSIONS:
        raise ValueError(f"schema version {version} not tested (supported: {SUPPORTED_VERSIONS}); "
                         f"offsets were derived but the embedded constants assume v13")
    return lay


def load_layout(path=None) -> Layout:
    """XML path given and readable -> derived layout; otherwise the embedded v13 constants."""
    if path:
        return parse_schema_xml(path)
    return EMBEDDED_V13


def flat_offsets(lay: Layout):
    """Offsets as a plain int64 vector for the numba scanner (order is part of the ABI, see extract.py)."""
    r, s, b, t, sn = lay.t_reset, lay.t_status, lay.t_book, lay.t_trade, lay.t_snapshot
    g = lambda gl, k: gl.offsets[k]
    return [
        r.block_length, r.root["transact_time"], g(r.group, "appl_id"), r.group.block_length,
        s.block_length, s.root["transact_time"], s.root["security_id"], s.root["security_trading_status"],
        b.block_length, b.root["transact_time"], b.root["match_event_indicator"], b.group.block_length,
        g(b.group, "md_entry_px"), g(b.group, "md_entry_size"), g(b.group, "security_id"), g(b.group, "rpt_seq"),
        g(b.group, "num_orders"), g(b.group, "md_price_level"), g(b.group, "md_update_action"), g(b.group, "md_entry_type"),
        t.block_length, t.root["transact_time"], t.root["match_event_indicator"], t.group.block_length,
        g(t.group, "md_entry_px"), g(t.group, "md_entry_size"), g(t.group, "security_id"), g(t.group, "rpt_seq"),
        g(t.group, "num_orders"), g(t.group, "aggressor_side"), g(t.group, "md_update_action"),
        sn.block_length, sn.root["last_msg_seq_num_processed"], sn.root["security_id"], sn.root["rpt_seq"], sn.root["transact_time"],
        sn.group.block_length, g(sn.group, "md_entry_px"), g(sn.group, "md_entry_size"), g(sn.group, "num_orders"),
        g(sn.group, "md_price_level"), g(sn.group, "md_entry_type"),
    ]


SCHEMA_FTP_URL = "ftp://ftp.cmegroup.com/SBEFix/Production/Templates/templates_FixBinary.xml"


def download_schema(dest, timeout=120):
    """Fetch the current production schema with curl (the VM reaches this FTP; browsers block ftp://)."""
    import subprocess
    subprocess.run(["curl", "-s", "-m", str(timeout), "-o", str(dest), SCHEMA_FTP_URL], check=True)
    return parse_schema_xml(dest)
