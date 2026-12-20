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


def test_session_statistics_count_only_buckets_with_a_trusted_book(tmp_path):
    """2026-12-19: `session_means` and the clock figure took every bucket. metrics.py blanks the book metrics where
    the book was not trusted, but volume is a plain sum that stays 0 - so the three Sunday afternoons of the
    February Bitcoin sample, on which the market is shut, counted as afternoons that traded nothing: a US-hours
    mean of 51 contracts where the trusted buckets give 59."""
    from src.analysis.liquidity_clock import session_means, session_table
    df = pd.read_parquet(_make_buckets(tmp_path, symbol="BTCH5"))
    df["in_us_cash"] = df["session_name"].isin(["us", "europe+us"])   # what `run_all build` adds
    # 15:00-21:00 UTC are New York 09:30-16:00 (EST): 18 buckets "europe+us", then 54 "us"; 00:00-03:55 UTC are "asia"
    df.loc[df.index[40:90], ["coverage", "volume"]] = [0.0, 0.0]      # 18:20-22:25 UTC: no book, no trades
    live = df["coverage"] >= 0.5
    assert int((live & df["in_us_cash"]).sum()) == 40 and int((live & (df["session_name"] == "us")).sum()) == 22
    sm = session_means(df, "volume")
    row = sm[sm["session_name"] == "us"].iloc[0]
    assert row["count"] == 22 and abs(row["mean"] - df.iloc[18:40]["volume"].mean()) < 1e-12
    assert set(sm["session_name"]) == {"us", "europe+us", "asia"} and sm[sm["session_name"] == "europe+us"]["count"].iloc[0] == 18
    t = session_table(df, metrics=("volume",))
    get = lambda s: t[t["session"] == s].iloc[0]
    assert get("us")["count"] == 40 and abs(get("us")["mean"] - df.loc[live & df["in_us_cash"], "volume"].mean()) < 1e-12
    assert get("asia")["count"] == 48 and get("europe")["count"] == 0 and np.isnan(get("europe")["mean"])
    # a table without the flag (metrics layer only): 09:30-16:00 New York time, read off the bucket start
    pd.testing.assert_frame_equal(session_table(df.drop(columns="in_us_cash"), metrics=("volume",)), t)


def test_us_cash_hours_follow_new_york_time_across_the_clock_change():
    from src.analysis.liquidity_clock import us_cash_hours
    t = pd.to_datetime(["2025-02-03T14:25Z", "2025-02-03T14:30Z", "2025-02-03T20:55Z", "2025-02-03T21:00Z",
                        "2025-03-10T13:25Z", "2025-03-10T13:30Z"], utc=True)   # 09:25 / 09:30 / 15:55 / 16:00, EST then EDT
    assert us_cash_hours(pd.DataFrame({"bucket_start_utc": t})).tolist() == [False, True, True, False, False, True]


def test_clock_curve_and_sample_label_leave_out_the_days_without_a_book(tmp_path):
    """The same rule for the figure - a day on which the market was shut is not a day that traded 0 - and the
    sample on the x axis is the one in the table, not a caption typed into the code (it said Feb-Apr 2025 under a
    figure of February alone)."""
    from src.analysis.liquidity_clock import liquidity_clock
    df = pd.read_parquet(_make_buckets(tmp_path, symbol="BTCH5"))
    shut = df.copy()                                                     # the same Chicago hours a week later, market shut
    shut["bucket_start_ns"] = shut["bucket_start_ns"] + 7 * 86_400 * S
    shut["bucket_start_utc"] = pd.to_datetime(shut["bucket_start_utc"], utc=True) + pd.Timedelta(weeks=1)
    shut[["coverage", "volume"]] = 0.0
    ax = liquidity_clock(pd.concat([df, shut], ignore_index=True), "volume", smooth=1).axes[0]
    curve = max(ax.lines, key=lambda ln: len(ln.get_xdata()))            # the curve, not the twin axis
    y = dict(zip(np.asarray(curve.get_xdata(), int), np.asarray(curve.get_ydata())))
    assert y[9 * 60] == df["volume"].iloc[0] and "sample 2025-02-03 to 2025-02-04" in ax.get_xlabel()
    matplotlib.pyplot.close("all")
