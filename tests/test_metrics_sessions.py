"""Metrics on a hand-computed toy event stream, and DST-safe session labels.

Run: pytest tests/test_metrics_sessions.py -v
"""
import numpy as np
import pandas as pd
import pytest

from src.mdp3.book import EV, ReplayResult
from src.mdp3.metrics import bucket_metrics
from src.mdp3.sessions import ASIA, EUROPE_US, label_sessions
from src.mdp3.schema import NULL64

T0 = 1_738_656_000_000_000_000
S = 1_000_000_000
P = lambda x: int(round(x * 1e9))


def _ev(t, bpx, bsz, apx, asz, db, da):
    return [t, t, 0, 1, bpx, bsz, 1, apx, asz, 1, db, da, 2, 2, (bpx + apx) // 2, apx - bpx]


def test_bucket_metrics_toy():
    ev = np.array([
        _ev(T0 + 0, P(6000.00), 10, P(6000.25), 8, 15, 8),
        _ev(T0 + 100 * S, P(6000.00), 12, P(6000.50), 8, 17, 8),
        _ev(T0 + 200 * S, P(6000.00), 12, P(6000.25), 8, 17, 8),
    ], dtype=np.int64)
    trades = np.array([[T0 + 150 * S, P(6000.25), 3, 1], [T0 + 250 * S, P(6000.00), 2, 0]], dtype=np.int64)
    res = ReplayResult(sid=1, events=ev, trades=trades, status=np.zeros((0, 2)), gaps=[(T0 + 150 * S, 4, 6)],
                       invalid=[(T0 + 260 * S, T0 + 280 * S, "gap")])
    df = bucket_metrics(res, T0, T0 + 600 * S, tick=0.25)
    assert len(df) == 2
    r = df.iloc[0]
    assert abs(r["coverage"] - (1 - 20 / 300)) < 1e-12
    assert abs(r["spread_ticks"] - (1 + 2 + 1) / 3) < 1e-9
    assert abs(r["spread_bp"] - (0.25 / 6000.125 + 0.5 / 6000.25 + 0.25 / 6000.125) / 3 * 1e4) < 1e-9
    assert abs(r["depth1_bid"] - (10 * 100 + 12 * 200) / 300) < 1e-9
    assert r["depth1_ask"] == 8 and r["depth5_bid"] == pytest.approx((15 * 100 + 17 * 200) / 300)
    assert abs(r["imbalance1"] - ((2 / 18) * 100 + (4 / 20) * 200) / 300) < 1e-9
    assert abs(r["imbalance5"] - ((7 / 23) * 100 + (9 / 25) * 200) / 300) < 1e-9
    r1 = np.log(6000.25 / 6000.125)
    assert abs(r["rv_bp"] - np.sqrt(2 * r1 ** 2) * 1e4) < 1e-9
    assert r["volume"] == 5 and r["trades"] == 2 and r["last_px"] == 6000.0 and r["high_px"] == 6000.25 and r["low_px"] == 6000.0
    assert r["gaps"] == 1 and r["n_events"] == 3 and r["trading_frac"] == 1.0
    assert df.iloc[1]["n_events"] == 0 and np.isnan(df.iloc[1]["spread_bp"]) and df.iloc[1]["coverage"] == 1.0


def test_low_coverage_hides_metrics():
    ev = np.array([_ev(T0, P(6000.00), 10, P(6000.25), 8, 15, 8)], dtype=np.int64)
    res = ReplayResult(sid=1, events=ev, trades=np.zeros((0, 4)), status=np.zeros((0, 2)), gaps=[],
                       invalid=[(T0 + 60 * S, -1, "gap")])
    df = bucket_metrics(res, T0, T0 + 300 * S)
    assert abs(df.iloc[0]["coverage"] - 0.2) < 1e-12 and np.isnan(df.iloc[0]["spread_bp"])


def test_empty_side_spread_is_nan_not_negative():
    ev = np.array([_ev(T0, NULL64, 0, P(6000.25), 8, 0, 8), _ev(T0 + 10 * S, P(6000.00), 5, P(6000.25), 8, 5, 8)], dtype=np.int64)
    res = ReplayResult(sid=1, events=ev, trades=np.zeros((0, 4)), status=np.zeros((0, 2)), gaps=[], invalid=[])
    df = bucket_metrics(res, T0, T0 + 300 * S)
    assert df.iloc[0]["spread_bp"] >= 0 and df.iloc[0]["depth1_bid"] == 5  # only the valid side contributes


def test_sessions_dst():
    ts = np.array([
        int(pd.Timestamp("2025-02-10T01:00:00Z").value),  # Tokyo 10:00 Mon -> Asia
        int(pd.Timestamp("2025-03-10T14:00:00Z").value),  # US on DST, UK not: London 14:00 GMT, NY 10:00 EDT
        int(pd.Timestamp("2025-03-31T14:00:00Z").value),  # both on DST: London 15:00 BST, NY 10:00 EDT
        int(pd.Timestamp("2025-02-10T22:30:00Z").value),  # Chicago 16:30 CST Mon -> maintenance halt
        int(pd.Timestamp("2025-03-10T21:30:00Z").value),  # Chicago 16:30 CDT Mon -> maintenance halt (UTC hour shifted)
    ])
    df = label_sessions(ts)
    assert list(df["session"]) == [ASIA, EUROPE_US, EUROPE_US, 0, 0]
    assert list(df["maintenance_halt"]) == [False, False, False, True, True]
    assert df.loc[3, "chicago_local_s"] == int(pd.Timestamp("2025-02-10T16:30:00").value // 10**9)
    assert df.loc[4, "chicago_local_s"] == int(pd.Timestamp("2025-03-10T16:30:00").value // 10**9)


@pytest.mark.xfail(strict=True, reason="Winston's pipeline change of 2026-12-19 (quotes cut by status messages, trading "
                                       "events only) is not ported onto this pipeline yet - docs/decisions.md D23. The test "
                                       "is kept as its specification; remove the mark when the port makes it pass.")
def test_non_trading_quotes_and_status_only_halts_do_not_enter_averages():
    from src.mdp3.schema import TradingStatus as ST

    ev = np.array([
        _ev(T0, P(6000), 10, P(6000.25), 8, 15, 12),
        _ev(T0 + 100*S, P(5000), 900, P(6100), 800, 990, 880),
        _ev(T0 + 200*S, P(6001), 16, P(6001.5), 11, 21, 18),
        _ev(T0 + 300*S, P(5000), 900, P(6100), 800, 990, 880),
    ], dtype=np.int64)
    ev[[1, 3], EV["trading"]] = 0
    status = np.array([[T0 + 50*S, ST.HALT], [T0 + 90*S, ST.PRE_OPEN], [T0 + 200*S, ST.READY]])
    res = ReplayResult(1, ev, np.zeros((0, 4)), status, [], [])
    df = bucket_metrics(res, T0, T0 + 600*S)
    first = df.iloc[0]
    assert first.trading_frac == 0.5 and first.n_events == 3
    assert first.spread_ticks == pytest.approx(5 / 3)
    assert first.spread_bp == pytest.approx((0.25 / 6000.125 + 1 / 6001.25) * 1e4 / 3)
    assert (first.depth1_bid, first.depth1_ask, first.depth5_bid, first.depth5_ask) == (14, 10, 19, 16)
    assert first.rv_bp == 0
    assert df.iloc[1].filter(regex="^(spread|depth|imbalance)").isna().all()
