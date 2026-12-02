"""inventory: what channels and templates a pcap contains, without decoding instruments.

    python -m src.pipeline.inventory FILE.pcap.zst [--limit-mb 256]

Use this first on a new capture: channels are UDP port - 14000 (310 = E-mini S&P, 318 = other equity
futures, 344 = CBOT rates, 382 = NYMEX crude & refined ...), templates are the SBE templateIds
(46 book, 47 MBO, 48 trades, 4 channel reset, 30 security status, 52 snapshot).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

from src.mdp3.extract import inventory_file

TEMPLATE_NAMES = {4: "ChannelReset4", 30: "SecurityStatus30", 33: "SecurityStatus33", 37: "MDIncrementalRefreshVolume37",
                  39: "MDIncrementalRefreshLimitsBanding39", 42: "MDIncrementalRefreshDailyStatistics42", 46: "MDIncrementalRefreshBook46",
                  47: "MDIncrementalRefreshOrderBook47", 48: "MDIncrementalRefreshTradeSummary48", 51: "MDIncrementalRefreshSessionStatistics51",
                  52: "SnapshotFullRefresh52", 53: "SnapshotFullRefreshOrderBook53", 54: "MDInstrumentDefinitionFuture54",
                  55: "MDInstrumentDefinitionOption55", 56: "MDInstrumentDefinitionSpread56"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pcap")
    ap.add_argument("--limit-mb", type=int, default=0, help="only look at the first N MB of the *compressed* file (0 = all)")
    a = ap.parse_args(argv)
    path = a.pcap
    tmp = None
    try:
        if a.limit_mb and path.endswith(".zst"):
            # zstd frames are independent, so a truncated prefix decompresses cleanly up to the cut
            fd, tmp = tempfile.mkstemp(suffix=".zst")
            with open(path, "rb") as src, os.fdopen(fd, "wb") as dst:
                dst.write(src.read(a.limit_mb << 20))
            path = tmp
        t0 = time.perf_counter()
        inv = inventory_file(path)
        inv["seconds"] = round(time.perf_counter() - t0, 2)
        inv["templates"] = {f"{TEMPLATE_NAMES.get(int(k), '?')}({k})": v for k, v in inv["templates"].items()}
        print(json.dumps(inv, indent=1))
    finally:
        if tmp:
            os.unlink(tmp)


if __name__ == "__main__":
    main()
