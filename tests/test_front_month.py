"""scripts/front_month.py: daily bucket files -> one table with the rolled front-month series.

Run: pytest tests/test_front_month.py -v
"""
import os
import subprocess
import sys

import numpy as np
import pandas as pd

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY_NS = 86400 * 10 ** 9
T0 = 1738368000 * 10 ** 9  # 2025-02-01 00:00:00 UTC
NAMES = ["20250203", "20250204", "20250205", "20250206"]


def _write_daily(tmp_path, symbol, value):
    """One daily file per date: the buckets of the previous evening (21:00-23:50 UTC, the warm-up) and of the
    date itself (00:00-23:50 UTC). The metric is `value` + the date's index, so a row shows where it came from."""
    d = tmp_path / "daily"
    d.mkdir(exist_ok=True)
    for i, name in enumerate(NAMES):
        date = pd.Timestamp(f"{name[:4]}-{name[4:6]}-{name[6:]}T00:00:00Z")
        start = int(date.value) - 3 * 3600 * 10 ** 9
        ns = np.arange(start, int(date.value) + DAY_NS, 300 * 10 ** 9)
        df = pd.DataFrame(dict(
            bucket_start_ns=ns, bucket_start_utc=pd.to_datetime(ns, utc=True), symbol=symbol, security_id=1, tick=0.25,
            coverage=1.0, spread_ticks=float(value + i), spread_bp=1.0, depth1_bid=10.0, depth1_ask=10.0,
            depth5_bid=50.0, depth5_ask=50.0, imbalance1=0.0, imbalance5=0.0, rv_bp=1.0, volume=float(i + 1),
            trades=i + 1, n_events=10, session_name="us", session="us", in_us_cash=True, maintenance_halt=False))
        df.to_parquet(d / f"{symbol}_{name}_{name}.parquet", index=False)


def test_front_month_rolls_and_drops_the_warm_up(tmp_path):
    _write_daily(tmp_path, "ESH5", 100)      # spread = 100 + index of the date
    _write_daily(tmp_path, "ESM5", 200)
    out = tmp_path / "ES.parquet"
    r = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "front_month.py"), "--buckets", str(tmp_path / "daily"),
                        "--first", NAMES[0], "--last", NAMES[-1], "--roll", NAMES[2], "--contracts", "ESH5", "ESM5",
                        "--front", "ES_front", "--out", str(out)], capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    assert r.returncode == 0, r.stderr[-800:]
    df = pd.read_parquet(out)
    assert set(df["symbol"]) == {"ESH5", "ESM5", "ES_front"}
    # each daily file holds 288 buckets of its own date and 36 of the previous evening: only the 288 are kept
    one = df[df["symbol"] == "ESH5"]
    assert len(one) == 288 * len(NAMES) and sorted(one["date"].unique()) == NAMES
    for name in NAMES:
        mine = one[one["date"] == name]["bucket_start_utc"]
        assert mine.min() >= pd.Timestamp(f"{name[:4]}-{name[4:6]}-{name[6:]}T00:00:00Z") and mine.max() < mine.min() + pd.Timedelta(days=1)
    # the front series: ESH5 before the roll date, ESM5 from it, and `contract` says which
    front = df[df["symbol"] == "ES_front"]
    assert sorted(front["contract"].unique()) == ["ESH5", "ESM5"]
    assert (front[front["date"] < NAMES[2]]["contract"] == "ESH5").all() and (front[front["date"] >= NAMES[2]]["contract"] == "ESM5").all()
    assert list(front.sort_values("bucket_start_ns")["spread_ticks"].unique()) == [100.0, 101.0, 202.0, 203.0]
    assert "date" in df.columns and "contract" in df.columns and df["symbol"].notna().all()


def test_front_month_needs_the_roll_inside_the_range(tmp_path):
    _write_daily(tmp_path, "ESH5", 100)
    _write_daily(tmp_path, "ESM5", 200)
    r = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "front_month.py"), "--buckets", str(tmp_path / "daily"),
                        "--first", NAMES[0], "--last", NAMES[-1], "--roll", "20250301", "--contracts", "ESH5", "ESM5",
                        "--front", "ES_front", "--out", str(tmp_path / "x.parquet")], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    assert r.returncode != 0 and "roll" in r.stderr + r.stdout


def test_front_month_rolls_more_than_once(tmp_path):
    """Bitcoin gets a new front month every few weeks: one roll date per roll, one contract more than rolls."""
    _write_daily(tmp_path, "BTCH5", 100)
    _write_daily(tmp_path, "BTCJ5", 200)
    _write_daily(tmp_path, "BTCK5", 300)
    out = tmp_path / "BTC.parquet"
    cmd = [sys.executable, os.path.join(REPO, "scripts", "front_month.py"), "--buckets", str(tmp_path / "daily"),
           "--first", NAMES[0], "--last", NAMES[-1], "--front", "BTC_front", "--out", str(out)]
    r = subprocess.run(cmd + ["--roll", NAMES[1], NAMES[2], "--contracts", "BTCH5", "BTCJ5", "BTCK5"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stderr[-800:]
    front = pd.read_parquet(out)
    front = front[front["symbol"] == "BTC_front"].sort_values("bucket_start_ns")
    assert list(front["spread_ticks"].unique()) == [100.0, 201.0, 302.0, 303.0]
    assert list(front["contract"].unique()) == ["BTCH5", "BTCJ5", "BTCK5"]
    r = subprocess.run(cmd + ["--roll", NAMES[2], "--contracts", "BTCH5", "BTCJ5", "BTCK5"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode != 0 and "one date per roll" in r.stderr + r.stdout
