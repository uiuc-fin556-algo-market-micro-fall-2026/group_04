"""Single entry point for loading pipeline output, so analysis code never reads files by hand.

The raw pcaps stay on the lab VM and are only touched by src/pipeline (layers 0-3 in AGENTS.md). What analysis
code consumes is the bucket Parquet that `run_all build` writes to /student_work/<netid>/buckets/.

Usage (placeholder until the first real Parquet exists):
    from src.data_loader import load_buckets
    df = load_buckets("/student_work/jiafeng4/buckets/ESH5_20250203_20250228.parquet")
"""
from pathlib import Path

import pandas as pd


def load_buckets(path) -> pd.DataFrame:
    """One row per (symbol, 5-minute UTC bucket). Columns are documented in src/mdp3/metrics.py."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"{path} — run `python -m src.pipeline.run_all build` first (docs/pipeline.md §2)")
    df = pd.read_parquet(path)
    cov = path.with_suffix("").with_suffix(".coverage.json")
    if not cov.exists():
        raise FileNotFoundError(f"{cov} missing: a bucket file without its coverage report is not trustworthy")
    return df
