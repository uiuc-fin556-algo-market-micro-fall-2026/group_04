"""Refuse to let data into the repo. Red line #1 as a mechanism, not a memory.

Usage:
    python scripts/check_no_data.py            # every file git tracks (used by CI and the test-suite)
    python scripts/check_no_data.py --staged   # only staged files (used by the pre-commit hook)

Fails (exit 1) if any tracked/staged file has a data-like extension or is larger than --max-mb.
Whitelist in ALLOW if a small synthetic fixture is ever needed (none today: tests generate their own bytes).
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

DATA_EXT = {".pcap", ".pcapng", ".zst", ".gz", ".zip", ".7z", ".tar", ".tgz", ".bz2", ".xz",
            ".npz", ".npy", ".parquet", ".feather", ".h5", ".hdf5", ".pkl", ".csv", ".tsv", ".dbn",
            ".key", ".pem", ".pcm", ".wav", ".mp3", ".mp4", ".mov"}
ALLOW = {  # relative paths that are legitimately in the repo despite the rules above
    # research/ladders: aggregated statistics, not market data (one row per ladder-day or per simulated design;
    # no prices, quotes, orders or timestamps from the feed). They are inputs of the paper's table/figure build.
    "research/ladders/paper/results/series.tsv",
    "research/ladders/paper/sim/out/calib.tsv",
    "research/ladders/paper/sim/out/main_sj0.6.tsv",
    "research/ladders/paper/sim/out/main_sj1.4.tsv",
}


def git_files(staged: bool) -> list[str]:
    cmd = ["git", "ls-files", "--cached", "--", "."] if not staged else ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    return [l.strip() for l in out.splitlines() if l.strip()]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--staged", action="store_true", help="check only staged (about-to-be-committed) files")
    ap.add_argument("--max-mb", type=float, default=5.0, help="fail on any tracked file larger than this")
    a = ap.parse_args(argv)
    root = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip()
    bad = []
    for f in git_files(a.staged):
        if f in ALLOW:
            continue
        ext = os.path.splitext(f)[1].lower()
        path = os.path.join(root, f)
        size = os.path.getsize(path) if os.path.exists(path) else 0
        if ext in DATA_EXT:
            bad.append((f, f"data-like extension {ext}"))
        elif size > a.max_mb * 1e6:
            bad.append((f, f"{size / 1e6:.1f} MB > {a.max_mb} MB"))
    if bad:
        print("REFUSING: these files look like data / are too large for the repo (AGENTS.md red line 1):", file=sys.stderr)
        for f, why in bad:
            print(f"  {f}: {why}", file=sys.stderr)
        print("If this already got committed: do NOT force-push. Tell the professor (history keeps it).", file=sys.stderr)
        return 1
    scope = "staged files" if a.staged else "tracked files"
    print(f"check_no_data: OK ({scope}, max {a.max_mb} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
