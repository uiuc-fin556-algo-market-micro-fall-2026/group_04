"""The price scale is read from the data: the feed's mantissa is 1e-9 of the instrument's display unit, not of a point.

Run: pytest tests/test_price_scale.py -v

Measured on the real feed on 2026-12-06: ESH5 at 6,041.75 arrives as 604,175,000,000,000 and a tick of 0.25 as
25,000,000,000. The pipeline assumed 1e9 a point until then, and so did the synthetic encoder, so the first
period build wrote spreads and prices a hundred times too large and no test saw it.
"""
import numpy as np

from src.mdp3 import synth as S
from src.mdp3.book import ReplayResult
from src.mdp3.metrics import bucket_metrics, raw_tick_size
from src.mdp3.schema import PRICE_SCALE

T0 = 1_738_656_000_000_000_000
SEC = 1_000_000_000
P = S.price  # the feed's convention: 0.01 index points of ES, in 1e-9


def _ev(t, bpx, bsz, apx, asz):
    return [t, t, 0, 1, bpx, bsz, 1, apx, asz, 1, bsz + 5, asz + 5, 2, 2, (bpx + apx) // 2, apx - bpx]


TICK = 25_000_000_000   # one tick of 0.25 in the feed's units (0.25 x 1e11)


def test_encoder_carries_prices_the_way_the_feed_does():
    assert P(6000.25) == 600_025_000_000_000 and P(0.25) == TICK


def test_raw_tick_size_and_scale_from_the_data():
    t = [T0 + i * SEC for i in range(8)]
    ev = np.array([_ev(t[i], P(6000.00 + 0.25 * (i % 3)), 10, P(6000.25 + 0.25 * (i % 3)), 8) for i in range(8)], dtype=np.int64)
    assert raw_tick_size(ev) == TICK
    trades = np.array([[t[0], P(6000.25), 5, 1], [t[1], P(6000.13), 3, 1]], np.int64)  # 6000.13: between ticks
    res = ReplayResult(sid=1, events=ev, trades=trades, status=np.zeros((0, 2), np.int64), gaps=[], invalid=[])
    df = bucket_metrics(res, T0, T0 + 8 * SEC, tick=0.25)
    assert abs(df["spread_ticks"].iloc[0] - 1) < 1e-9                       # one tick, not a hundred
    assert abs(df["spread_bp"].iloc[0] - 0.25 / 6000.125 * 1e4) < 1e-3       # about 0.42 bp (mids differ a little)
    assert df["last_px"].iloc[0] == 6000.13 and df["low_px"].iloc[0] == 6000.13 and df["high_px"].iloc[0] == 6000.25
    assert df.attrs["price_scale"] == 1e11 and df.attrs["raw_units_per_tick"] == TICK
    assert df.attrs["trades_off_tick_grid"] == 1                             # reported, not changed


def test_explicit_scale_and_fallback():
    t = [T0 + i * SEC for i in range(4)]
    ev = np.array([_ev(t[i], P(6000.25), 10, P(6000.25), 8) for i in range(4)], dtype=np.int64)   # one distinct price
    trades = np.array([[t[0], P(6000.25), 5, 1]], np.int64)
    res = ReplayResult(sid=1, events=ev, trades=trades, status=np.zeros((0, 2), np.int64), gaps=[], invalid=[])
    assert raw_tick_size(ev) == 0
    forced = bucket_metrics(res, T0, T0 + 4 * SEC, tick=0.25, price_scale=1e9)   # what the pipeline assumed until 2026-12-06
    assert forced["last_px"].iloc[0] == 600_025.0
    assert PRICE_SCALE == 1e11
    fallback = bucket_metrics(res, T0, T0 + 4 * SEC, tick=0.25)                # cannot be read: the ES convention
    assert fallback["last_px"].iloc[0] == 6000.25
    assert fallback.attrs["price_scale"] == PRICE_SCALE and fallback.attrs["raw_units_per_tick"] == 0
