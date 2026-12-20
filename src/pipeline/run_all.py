"""run_all: the batch driver (process pool over files, resumable, logged).

    # 0. first hour on the VM: what is in a file?
    python -m src.pipeline.run_all inventory --root /db_pcaps/glbx_pcaps --date 20250203 --hour 1500

    # 1. extract entries for 3 contracts over a date range (resumable: existing .npz are skipped)
    python -m src.pipeline.run_all extract --root /db_pcaps/glbx_pcaps --dates 20250203-20250228 \
        --out /student_work/jiafeng4/entries --sids 5002 4916 42002219 --ports 14310 14344 --workers 16

    # 2. one Parquet per contract over the same range (warm-up files from the previous evening included)
    python -m src.pipeline.run_all build --root /db_pcaps/glbx_pcaps --entries /student_work/jiafeng4/entries \
        --dates 20250203-20250228 --contracts ESH5:5002:0.25 ESM5:4916:0.25 ZFH5:42002219:0.015625 \
        --out /student_work/jiafeng4/buckets

Workers = one per (zstd decompression + numba scan) pipeline; the decompressor is single-threaded per
file, so --workers ≈ cores. Each worker holds one 16 MB chunk plus its output arrays, not the file.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import multiprocessing as mp
import os
import sys
import time
import traceback

from src.mdp3.extract import inventory_file

_G = {}


def _dates(spec: str):
    if "-" in spec:
        a, b = spec.split("-", 1)
        d0, d1 = dt.date(int(a[:4]), int(a[4:6]), int(a[6:])), dt.date(int(b[:4]), int(b[4:6]), int(b[6:]))
    else:
        d0 = d1 = dt.date(int(spec[:4]), int(spec[4:6]), int(spec[6:]))
    out, d = [], d0
    while d <= d1:
        out.append(d.strftime("%Y%m%d"))
        d += dt.timedelta(days=1)
    return out


def _files_for(root: str, dates, hour_from: int = 0, hour_to: int = 2359):
    files = []
    for d in dates:
        for f in sorted(glob.glob(os.path.join(root, d, "*.pcap.zst"))):
            hhmm = int(f.rsplit("T", 1)[1][:4])
            if hour_from <= hhmm <= hour_to:
                files.append(f)
    return files


def trading_day_files(root: str, entries_dir: str, dates):
    """(files, n_warmup, n_missing): the entry files of the trading days `dates` plus the warm-up files of the
    evening before the first one (21:00 UTC onward - the Globex session of the first date starts there)."""
    d_prev = (dt.date(int(dates[0][:4]), int(dates[0][4:6]), int(dates[0][6:])) - dt.timedelta(days=1)).strftime("%Y%m%d")
    warm = _files_for(root, [d_prev], 2100, 2359)  # previous evening from 21:00 UTC: contains the session reset
    body = _files_for(root, dates)
    files = [os.path.join(entries_dir, os.path.basename(f)[:-len(".pcap.zst")] + ".npz") for f in warm + body]
    missing = [f for f in files if not os.path.exists(f)]
    return [f for f in files if os.path.exists(f)], len(warm), len(missing)


def _extract_worker(path: str):
    from src.pipeline.extract_file import extract_one
    g = _G
    try:
        meta = extract_one(path, g["out"], g["sids"], g["ports"], g.get("schema"), g.get("chunk_mb", 16) << 20)
        return dict(file=os.path.basename(path), ok=True, seconds=meta["seconds"], book=meta["book"], trade=meta["trade"],
                    gap=meta["gap"], mb_per_s=meta["mb_per_s"])
    except Exception as e:  # noqa: BLE001
        return dict(file=os.path.basename(path), ok=False, error=f"{type(e).__name__}: {e}", tb=traceback.format_exc())


def _init(out, sids, ports, schema, chunk_mb):
    _G.update(out=out, sids=sids, ports=ports, schema=schema, chunk_mb=chunk_mb)


def cmd_extract(a):
    dates = _dates(a.dates)
    files = _files_for(a.root, dates, a.hour_from, a.hour_to)
    os.makedirs(a.out, exist_ok=True)
    todo = [f for f in files if not os.path.exists(os.path.join(a.out, os.path.basename(f)[:-len(".pcap.zst")] + ".npz"))]
    if a.limit:
        todo = todo[: a.limit]
    print(f"[run_all] {len(files)} files in range, {len(files) - len(todo)} already done, {len(todo)} to do, workers={a.workers}", flush=True)
    if not todo:
        return 0
    t0 = time.perf_counter()
    done = 0
    fail = 0
    with mp.get_context(a.mp_start).Pool(a.workers, initializer=_init, initargs=(a.out, a.sids, a.ports, a.schema, a.chunk_mb)) as pool:
        with open(os.path.join(a.out, "_extract_log.jsonl"), "a", encoding="utf-8") as log:
            for r in pool.imap_unordered(_extract_worker, todo, chunksize=1):
                done += 1
                fail += 0 if r["ok"] else 1
                log.write(json.dumps(r) + "\n")
                log.flush()
                el = time.perf_counter() - t0
                eta = el / done * (len(todo) - done)
                msg = f"[{done}/{len(todo)}] {r['file']} " + (f"{r['seconds']:.0f}s {r['mb_per_s']:.0f} MB/s book={r['book']} trade={r['trade']} gaps={r['gap']}" if r["ok"] else f"FAILED {r['error']}")
                print(msg + f" | elapsed {el/60:.1f} min, eta {eta/60:.1f} min", flush=True)
    print(f"[run_all] extract finished: {done - fail} ok, {fail} failed, {(time.perf_counter() - t0)/60:.1f} min", flush=True)
    return 1 if fail else 0


def cmd_build(a):
    from src.pipeline.build_buckets import build
    dates = _dates(a.dates)
    files, n_warm, missing = trading_day_files(a.root, a.entries, dates)
    print(f"[run_all] build: {len(files)} entry files ({n_warm} warm-up), {missing} missing", flush=True)
    rc = 0
    for spec in a.contracts:
        symbol, sid, tick = spec.split(":")
        out = os.path.join(a.out, f"{symbol}_{dates[0]}_{dates[-1]}.parquet")
        try:
            cov = build(files, int(sid), symbol, float(tick), out, depth=a.depth, bucket_min=a.bucket_min,
                        min_coverage=a.min_coverage, bootstrap=a.bootstrap, learn_streak=a.learn_streak)
            s = {k: cov[k] for k in ("symbol", "events", "trades", "gaps", "invalid_intervals", "level_mismatch", "seconds",
                                     "learn_checks", "learn_mismatch", "learn_untrust", "first_trusted_ts")}
            print(f"[run_all] {out}: {json.dumps(s)}", flush=True)
        except Exception as e:  # noqa: BLE001
            rc = 1
            print(f"[run_all] FAILED {spec}: {type(e).__name__}: {e}", flush=True)
    return rc


def cmd_inventory(a):
    files = _files_for(a.root, _dates(a.date), a.hour, a.hour) if a.hour is not None else _files_for(a.root, _dates(a.date))
    for f in files[: a.limit]:
        inv = inventory_file(f, a.chunk_mb << 20)
        inv["templates"] = {k: v for k, v in inv["templates"].items()}
        print(json.dumps(inv, indent=1), flush=True)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("--root", required=True)
    e.add_argument("--dates", required=True, help="YYYYMMDD or YYYYMMDD-YYYYMMDD")
    e.add_argument("--hour-from", type=int, default=0)
    e.add_argument("--hour-to", type=int, default=2359)
    e.add_argument("--out", required=True)
    e.add_argument("--sids", nargs="+", type=int, required=True)
    e.add_argument("--ports", nargs="*", type=int, default=[])
    e.add_argument("--schema", default=None)
    e.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    e.add_argument("--chunk-mb", type=int, default=16)
    e.add_argument("--limit", type=int, default=0, help="stop after N files (pilot)")
    e.add_argument("--mp-start", default="fork" if sys.platform != "win32" else "spawn")
    e.set_defaults(fn=cmd_extract)
    b = sub.add_parser("build")
    b.add_argument("--root", required=True)
    b.add_argument("--entries", required=True)
    b.add_argument("--dates", required=True)
    b.add_argument("--contracts", nargs="+", required=True, help="SYMBOL:SECURITYID:TICK")
    b.add_argument("--out", required=True)
    b.add_argument("--depth", type=int, default=5)
    b.add_argument("--bucket-min", type=int, default=5)
    b.add_argument("--min-coverage", type=float, default=0.5)
    b.add_argument("--bootstrap", choices=("reset", "learn"), default="learn",
                   help="learn (default): the book is learned from the first update (captures without reset markers, D15); "
                        "reset: only after a ChannelReset4 re-send / J entry / snapshot")
    b.add_argument("--learn-streak", type=int, default=100)
    b.set_defaults(fn=cmd_build)
    i = sub.add_parser("inventory")
    i.add_argument("--root", required=True)
    i.add_argument("--date", required=True)
    i.add_argument("--hour", type=int, default=None, help="e.g. 1500 for the T150000 file")
    i.add_argument("--limit", type=int, default=1)
    i.add_argument("--chunk-mb", type=int, default=16)
    i.set_defaults(fn=cmd_inventory)
    a = ap.parse_args(argv)
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
