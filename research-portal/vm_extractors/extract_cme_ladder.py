#!/usr/bin/env python3
"""Rebuild F2 on the VM. Run with python3 extract_cme_ladder.py --help."""
import argparse
import csv
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path("/student_work/ziw5")
PIPE = ROOT / "cme-ladder-price-discovery/pipeline"
CAP = Path("/db_pcaps/glbx_pcaps")
DAY, DATE = "20250204", "2025-02-04"
# Full and small roots, size ratio, nearby maturity candidates.
MARKETS = {
    "gold": ("GC", "MGC", 10, "JM"),
    "silver": ("SI", "SIL", 5, "HK"),
    "copper": ("HG", "MHG", 10, "HK"),
    "crude": ("CL", "MCL", 10, "HJK"),
    "soybeans": ("ZS", "XK", 5, "HK"),
}
sys.dont_write_bytecode = True
sys.path.insert(0, str(PIPE / "analysis"))
import pairrep as pr


def run(*args, **kwargs):
    start = time.monotonic()
    subprocess.run(args, check=True, **kwargs)
    print(*args[:2], round(time.monotonic() - start, 2), "seconds", flush=True)


def discover(work):
    symbols = [root + month + "5" for big, small, _, months in MARKETS.values()
               for month in months for root in (big, small)]
    found = {}
    for stamp in ("133000", "134000"):
        path = CAP / "20250202" / f"dc3-glbx-a-20250202T{stamp}.pcap.zst"
        result = subprocess.check_output(
            ["bash", "-o", "pipefail", "-c", 'zstd -dc "$1" | "$2" discover',
             "_", path, PIPE / "build/mdp3x"], text=True)
        for line in result.splitlines():
            f = line.split("\t")
            if len(f) < 11 or f[0] != "D" or f[2] != "54" or f[7] != "FUT":
                continue
            symbol = f[4]
            if symbol in symbols and f[6] == symbol[:-2]:
                row = (f[3], f[5], symbol, f[9], f[10])
                if found.setdefault(symbol, row) != row:
                    raise ValueError(f"Conflicting definitions for {symbol}")
    (work / "sids").write_text("".join(" ".join(found[s]) + "\n" for s in symbols))


def table(path):
    with path.open() as stream:
        return [r for r in csv.DictReader(stream, delimiter="\t") if r["session_date"] == DATE]


def analyze(work):
    files = sorted((work / "raw" / DAY).glob("*.done"))
    if len(files) != 144:
        raise RuntimeError("Incomplete capture day")
    sids = work / "sids"
    run(PIPE / "build/mdp3book", "--sids", sids, "--out", work / DAY,
        "--warmup", "0", "--tail", "0", "--grid-ms", "1000", "--events",
        *(p.with_suffix("") for p in files))
    run(sys.executable, PIPE / "analysis/clock.py", sids, work / (DAY + ".bkt.tsv"), work)
    front = {r["product"]: r["contract"] for r in table(work / "front.tsv")}
    specs = {s: (sid, tick, disp) for sid, group, s, tick, disp in
             map(str.split, sids.read_text().splitlines())}
    # pairs_build format, including ZS-XK which is absent from its registry.
    pairs = work / "pairs.tsv"
    with pairs.open("w") as out:
        for big, small, ratio, _ in MARKETS.values():
            mat = front[big][-2:]
            if front[small][-2:] != mat:
                raise ValueError(f"Unmatched fronts for {big}-{small}")
            b, tb, db = specs[front[big]]
            s, ts, ds = specs[front[small]]
            print(f"{big}-{small}:{mat}", b, s, ratio, tb, db, ts, ds, sep="\t", file=out)
    run(PIPE / "build/pairlab", "--pairs", pairs, "--date", DAY, "--out",
        work / "stats.tsv", work / (DAY + ".ev.zst"))


def fit(stats, name):
    key = (DATE, name, "1", "20")
    v = pr.unpack_v(stats["V"][key], 20)
    mid = pr.vecm(v, 20)
    micro = pr.vecm(pr.unpack_v(stats["U"][key], 20), 20)
    p = v["P"]
    beta = pr.solve(v["XX"], v["XY"])
    inverse = pr.solve(v["XX"], [[float(i == j) for j in range(p)] for i in range(p)])
    for eq in range(2):
        ssr = v["YY"][2 * eq] - sum(beta[i][eq] * v["XY"][i][eq] for i in range(p))
        se = math.sqrt(ssr / (v["n"] - p) * inverse[1][1])
        alpha = beta[1][eq]
        row = dict(alpha=round(alpha, 6), t_stat=round(alpha / se, 2))
        for field, places in (("IS", 6), ("CS", 4), ("ILS", 6)):
            share = mid[field.lower() + "S"]
            row[field] = round(share if eq else 1 - share, places)
        bias = 100 * (mid["isS"] - micro["isS"])
        row.update(midquote_bias=round(bias if eq else -bias, 1),
                   midquote_bias_unit="IS pp (Midquote − Microprice)")
        yield row


def aggregate(clock, pair_file, markets=MARKETS):
    stats = pr.read_rows([pair_file])
    front = {r["product"]: r["contract"] for r in table(clock / "front.tsv")}
    volumes = {(r["product"], r["session"]): float(r["vol_per_h"])
               for r in table(clock / "session_daily.tsv")}
    data = {}
    for commodity, (big, small, _, _) in markets.items():
        name = f"{big}-{small}:{front[big][-2:]}"
        rows = []
        for asset, metrics in zip((big, small), fit(stats, name)):
            volume = {session: round(volumes[asset, session.lower()] * hours)
                      for session, hours in (("Asia", 6), ("Europe", 6.5), ("US", 6.5))}
            tier = "Full" if asset == big else "Mini" if asset == "XK" else "Micro"
            rows.append(dict(symbol=front[asset], timestamp=DATE + "T00:00:00Z",
                             bids=[], asks=[], tier=tier, session_volume=volume, **metrics))
        data[commodity] = rows
    return data


def export(work, out):
    data = aggregate(work, work / "stats.tsv")
    out.mkdir(parents=True, exist_ok=True)
    for filename, payload in (("cme_ladder", {"commodities": data}),
                              ("manifest_vm_coverage_cme_ladder", list(data))):
        (out / (filename + ".json")).write_text(json.dumps(
            payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path.cwd())
    parser.add_argument("--workers", type=int, choices=range(1, 13), default=12)
    args = parser.parse_args()
    os.nice(max(0, 10 - os.nice(0)))
    with tempfile.TemporaryDirectory(dir=ROOT, prefix="f2_") as tmp:
        work = Path(tmp)
        os.environ.update(TMPDIR=tmp, P=str(args.workers), GLBX=str(CAP),
                          KINDS="book trade snap", XARGS="", ZSTD_NBTHREADS="1",
                          PYTHONDONTWRITEBYTECODE="1")
        discover(work)
        run("bash", PIPE / "scripts/extract_days.sh", work / "sids",
            "14340,14360,14382", work / "raw", DAY)
        analyze(work)
        export(work, args.out)
