"""mdp3: CME MDP 3.0 (SBE schema id=1, v13) pcap -> order-book -> liquidity metrics.

Pipeline (see src/pipeline):
    extract   pcap(.zst) -> compact per-file entry arrays (book / trade / reset / status / snapshot / gaps)
    build     entries (sorted by time across files) -> MBP book replay -> top-of-book event stream
    metrics   event stream + trades -> time-weighted per-bucket spread / depth / imbalance / realised vol

Design rules (course red lines): code only, no market data in the repo; every number regenerable from
these scripts; book state is only trusted after a ChannelReset / BookReset / snapshot, and coverage is
reported instead of hidden.
"""
from .schema import EMBEDDED_V13, Layout, load_layout, parse_schema_xml, flat_offsets, NULL32, NULL64, PRICE_SCALE  # noqa: F401
from .extract import Scanner, Extraction, scan_file, have_numba, BOOK_COLS, TRADE_COLS, RESET_COLS, STATUS_COLS, SNAP_COLS, GAP_COLS  # noqa: F401

__all__ = ["load_layout", "parse_schema_xml", "Scanner", "scan_file", "have_numba", "Layout"]
