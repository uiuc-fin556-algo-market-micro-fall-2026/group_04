"""sanity_check.py and the analysis starter work on synthetic bucket output.

Run: pytest tests/test_sanity_and_analysis.py -v
"""
import importlib.util
import json
import sys
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
from src.mdp3.book import EV, ReplayResult  # noqa: E402
from src.mdp3.metrics import bucket_metrics  # noqa: E402
from src.mdp3.sessions import label_sessions  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
T0 = int(pd.Timestamp("2025-02-03T15:00:00Z").value)  # 09:00 CST -> covers the US cash open, lunch and the reopen
S = 1_000_000_000
P = lambda x: int(round(x * 1e9))


def _load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_buckets(tmp_path, symbol="ESH5", negative_spread=False) -> Path:
    rows, trades = [], []
    # 10:00 EST (15:00 UTC) -> 22:00 EST: covers the US cash open window, lunch, the 16:00 CT halt and the 17:00 CT reopen
    for i in range(156):
        t = T0 + i * 300 * S
        ct = pd.Timestamp(t, tz="UTC").tz_convert("America/Chicago")
        hm = ct.hour * 60 + ct.minute
        vol = 500 if (570 <= hm < 600 or 1020 <= hm < 1050) else (50 if 690 <= hm < 750 else 200)
        rows.append([t, t, 0, 1, P(6000.0), 10, 1, P(6000.25), 8, 1, 15, 8, 2, 2, P(6000.125), P(0.25)])
        trades.append([t + 60 * S, P(6000.1), vol, 1])
    ev = np.array(rows, dtype=np.int64)
    res = ReplayResult(sid=5002, events=ev, trades=np.array(trades, dtype=np.int64), status=np.zeros((0, 2), np.int64), gaps=[],
                       invalid=[])
    df = bucket_metrics(res, T0, T0 + 156 * 300 * S, tick=0.25)
    sess = label_sessions(df["bucket_start_ns"].to_numpy())
    df["session_name"] = sess["session_name"].to_numpy()
    df["symbol"] = symbol
    if negative_spread:
        # the metrics layer never emits a negative spread (ask <= bid events are dropped), so a negative value can only
        # come from tampering / a bug downstream: inject one to prove the checker catches it
        df.loc[df.index[10], "spread_ticks"] = -1.0
    out = tmp_path / f"{symbol}_test.parquet"
    df.to_parquet(out, index=False)
    (tmp_path / f"{symbol}_test.coverage.json").write_text(json.dumps({"symbol": symbol, "events": len(ev), "gaps": 0,
                                                                        "invalid_intervals": 0, "level_mismatch": 0,
                                                                        "price_scale": df.attrs.get("price_scale", 0.0)}), encoding="utf-8")
    return out


def test_sanity_check_passes_and_catches_negative_spread(tmp_path, capsys):
    sc = _load_script("sanity_check")
    good = _make_buckets(tmp_path)
    assert sc.main(["--parquet", str(good)]) == 0
    out = capsys.readouterr().out
    assert "all hard checks passed" in out and "us_cash_open_09:30" in out
    bad = _make_buckets(tmp_path, symbol="BAD", negative_spread=True)
    assert sc.main(["--parquet", str(bad)]) == 1
    assert sc.main(["--parquet", str(good), "--compare", str(good)]) == 0


def test_sanity_check_catches_a_spread_below_one_tick_and_a_file_without_a_price_scale(tmp_path, capsys):
    """The first period build (2026-12-06) had spreads a hundred times too large and nothing looked; the
    mirror image - a spread smaller than the tick - is what a wrong scale looks like the other way round."""
    sc = _load_script("sanity_check")
    f = _make_buckets(tmp_path, symbol="TINY")
    df = pd.read_parquet(f)
    df.loc[df.index[5], "spread_ticks"] = 0.01
    df.to_parquet(f, index=False)
    assert sc.main(["--parquet", str(f)]) == 1
    assert "below one tick" in capsys.readouterr().err
    old = _make_buckets(tmp_path, symbol="OLD")
    cov_path = old.with_name(old.stem + ".coverage.json")
    cov = json.loads(cov_path.read_text(encoding="utf-8"))
    del cov["price_scale"]
    cov_path.write_text(json.dumps(cov), encoding="utf-8")
    assert sc.main(["--parquet", str(old)]) == 1
    assert "no price_scale" in capsys.readouterr().err


def test_sanity_check_fails_when_the_book_was_never_trusted(tmp_path, capsys):
    """2026-12-05: a real trading day came out with events = 0 and coverage 0, and the checker still said
    'all hard checks passed'. A file with no trusted book is a failure."""
    sc = _load_script("sanity_check")
    p = _make_buckets(tmp_path, symbol="COLD")
    cov = p.with_name("COLD_test.coverage.json")
    d = json.loads(cov.read_text(encoding="utf-8"))
    d["events"] = 0
    cov.write_text(json.dumps(d), encoding="utf-8")
    assert sc.main(["--parquet", str(p)]) == 1
    assert "events = 0" in capsys.readouterr().err


def test_volume_profile_open_gt_lunch(tmp_path):
    sc = _load_script("sanity_check")
    good = _make_buckets(tmp_path)
    prof = sc.volume_profile(pd.read_parquet(good))
    assert prof.loc[0, "us_cash_open_09:30"] > prof.loc[0, "lunch_11:30"]
    assert prof.loc[0, "globex_reopen_17:00"] > prof.loc[0, "lunch_11:30"]


def test_liquidity_clock_figure_renders(tmp_path):
    from src.analysis.liquidity_clock import liquidity_clock, session_means
    good = _make_buckets(tmp_path)
    df = pd.read_parquet(good)
    fig = liquidity_clock(df, "spread_bp", smooth=1, save=str(tmp_path / "clock.png"))
    assert (tmp_path / "clock.png").stat().st_size > 0
    sm = session_means(df, "spread_bp")
    assert {"us", "asia", "europe+us"} <= set(sm["session_name"])  # this synthetic day has no Europe-only stretch
    matplotlib.pyplot.close("all")


def test_liquidity_clock_curve_shares_the_axis_unit(tmp_path):
    """2026-12-19: the first full-period build squeezed every curve into the first 1/60 of the x axis - the session
    shading and the ticks are minutes of the Chicago day, the curve was plotted in hours."""
    from src.analysis.liquidity_clock import liquidity_clock
    fig = liquidity_clock(pd.read_parquet(_make_buckets(tmp_path)), "spread_bp", smooth=1)
    ax = fig.axes[0]
    curve = max(ax.lines, key=lambda ln: len(ln.get_xdata()))     # not the session axvlines
    x = np.asarray(curve.get_xdata(), dtype=float)
    assert x.min() > 8 * 60 and x.max() > 21 * 60   # 09:00-22:00 CST in minutes, the unit the shading is drawn in
    assert ax.get_xticks().max() >= 24 * 60 - 1
    matplotlib.pyplot.close("all")


def test_liquidity_clock_shades_the_us_cash_session_in_chicago_time(tmp_path):
    """2026-12-19: the US cash session is 09:30-16:00 New York, which is 08:30-15:00 on the clock's own Chicago x axis.
    The band was drawn at 09:30-16:00 and labelled CT, one hour late: the cash-open spike sat outside it."""
    from src.analysis.liquidity_clock import liquidity_clock
    fig = liquidity_clock(pd.read_parquet(_make_buckets(tmp_path)), "spread_bp", smooth=1)
    spans = sorted((round(p.get_x()), round(p.get_width())) for p in fig.axes[0].patches)
    assert (8 * 60 + 30, 6 * 60 + 30) in spans
    matplotlib.pyplot.close("all")
