"""extract: pcap(.zst) -> <basename>.npz with the entry arrays for the requested SecurityIDs.

    python -m src.pipeline.extract_file /db_pcaps/glbx_pcaps/20250203/dc3-glbx-a-20250203T150000.pcap.zst \
        --out /student_work/jiafeng4/entries --sid 5002 42005347 --ports 14310

--ports is optional but a 7x speed-up: the channel (= UDP port - 14000) the instrument lives on.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

from src.mdp3 import extract as ex
from src.mdp3.schema import load_layout


def extract_one(path: str, out_dir: str, sids, ports=(), schema=None, chunk_bytes=1 << 24) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.basename(path)
    name = base[:-len(".pcap.zst")] if base.endswith(".pcap.zst") else (base[:-5] if base.endswith(".pcap") else base)
    out_npz = os.path.join(out_dir, name + ".npz")
    out_json = os.path.join(out_dir, name + ".json")
    t0 = time.perf_counter()
    sc = ex.Scanner(sids=sids, ports=ports, layout=load_layout(schema), chunk_bytes=chunk_bytes)
    n_msgs = sc.scan_file(path)
    res = sc.result()
    elapsed = time.perf_counter() - t0
    size = os.path.getsize(path)
    np.savez_compressed(out_npz, book=res.book, trade=res.trade, reset=res.reset, status=res.status, snap=res.snap, gap=res.gap,
                        sids=np.asarray(sorted(set(int(s) for s in sids)), dtype=np.int64),
                        ports=np.asarray(sorted(set(int(p) for p in ports)), dtype=np.int64))
    meta = dict(file=path, bytes=size, seconds=round(elapsed, 3), mb_per_s=round(size / 1e6 / max(elapsed, 1e-9), 1),
                numba=ex.have_numba(), messages_seen=n_msgs, **res.summary(),
                columns=dict(book=ex.BOOK_COLS, trade=ex.TRADE_COLS, reset=ex.RESET_COLS, status=ex.STATUS_COLS,
                             snap=ex.SNAP_COLS, gap=ex.GAP_COLS))
    with open(out_json, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=1, ensure_ascii=False)
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pcap", help=".pcap or .pcap.zst (classic pcap, nanosecond timestamps)")
    ap.add_argument("--out", required=True, help="output directory for <basename>.npz/.json")
    ap.add_argument("--sid", nargs="+", type=int, required=True, help="SecurityIDs to keep (e.g. 5002 for ESH5)")
    ap.add_argument("--ports", nargs="*", type=int, default=[], help="UDP ports to keep (= 14000 + channel); default all")
    ap.add_argument("--schema", default=None, help="templates_FixBinary.xml (optional; embedded v13 offsets otherwise)")
    ap.add_argument("--chunk-mb", type=int, default=16)
    a = ap.parse_args(argv)
    meta = extract_one(a.pcap, a.out, a.sid, a.ports, a.schema, a.chunk_mb << 20)
    print(json.dumps({k: v for k, v in meta.items() if k != "columns"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
