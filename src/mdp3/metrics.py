"""Per-bucket liquidity metrics from the top-of-book event stream (book.py) and trades.

Bucket = fixed UTC interval (default 5 min). Every metric is either time-weighted over the valid part of
the bucket or a plain sum; coverage and trading fraction are reported alongside so that nobody reads a
bucket that was mostly invalid or halted. Prices are the feed's mantissas on input; they are converted to points
with a scale that ``raw_tick_size`` reads from the data (see there), or with ``price_scale`` when it is given.

Definitions (spread and depth use outright levels only; implied entries never enter the book):
    spread_ticks       (ask1 - bid1) / tick
    spread_bp         (ask1 - bid1) / mid * 1e4              (time-weighted)
    depth1, depth5    sum of displayed size at L1 / L1..L5 per side   (time-weighted, each side independently)
    imbalance1        (bid_depth1 - ask_depth1) / (bid_depth1 + ask_depth1)
    imbalance5        same with L1..L5
    rv_bp             sqrt(sum of squared log mid returns between consecutive valid events in the bucket) * 1e4
    volume, trades    from MDIncrementalRefreshTradeSummary48 entries
Sanity checks the plan asks for (spreads never negative, open volume > lunch, rerun = same result) are
asserted on real output by tests/test_metrics_sessions.py on synthetic data and by scripts/sanity_check.py on
Parquet output.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

from .book import EV, ReplayResult
from .schema import NULL64, PRICE_SCALE

BUCKET_NS = 5 * 60 * 1_000_000_000


def _valid_mask(ev: np.ndarray):
    return (ev[:, EV["bid_px"]] != NULL64) & (ev[:, EV["ask_px"]] != NULL64) & (ev[:, EV["bid_px"]] > 0) & (ev[:, EV["ask_px"]] > ev[:, EV["bid_px"]])


def raw_tick_size(events: np.ndarray) -> int:
    """One price step of the instrument in the feed's raw units: the greatest common divisor of the distances
    between the distinct bid and ask prices it quotes (order prices lie on the tick grid).

    CME publishes a price as a mantissa in 1e-9 of the instrument's *display unit*, which for ES is 0.01 index
    points: 6,041.75 arrives as 604,175,000,000,000 and a tick of 0.25 as 25,000,000,000 - a hundred times
    what "PRICE9, nine implied decimals" suggests. The Dec-1 code assumed 1e9 a point and so did the synthetic
    encoder, so every test agreed; measured on the real feed on 2026-12-06. Trade prices are left out on purpose:
    a settlement-price trade can lie between ticks. 0 when fewer than two distinct prices are quoted."""
    u = np.unique(np.concatenate([events[:, EV["bid_px"]], events[:, EV["ask_px"]]]))
    u = u[(u > 0) & (u != NULL64)]
    if len(u) < 2:
        return 0
    d = np.diff(u)
    return int(np.gcd.reduce(d[d > 0]))


def _time_weighted(ts: np.ndarray, values: np.ndarray, mask: np.ndarray, edges: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Sum of value*dt and sum of dt per bucket for rows where mask is True. dt runs to the next event (any state)
    or the bucket edge, whichever is first."""
    num = np.zeros(len(edges) - 1)
    den = np.zeros(len(edges) - 1)
    if len(ts) == 0:
        return num, den
    nxt = np.r_[ts[1:], edges[-1]]
    bi = np.searchsorted(edges, ts, side="right") - 1
    ok = (bi >= 0) & (bi < len(num))
    end_of_bucket = np.where(ok, edges[np.clip(bi + 1, 0, len(edges) - 1)], edges[0])
    dt_all = np.minimum(nxt, end_of_bucket) - ts  # an event never weights past its own bucket
    ok &= mask & (dt_all > 0)
    np.add.at(num, bi[ok], values[ok] * dt_all[ok])
    np.add.at(den, bi[ok], dt_all[ok])
    return num, den


def _invalid_time_in_buckets(invalid, edges: np.ndarray) -> np.ndarray:
    out = np.zeros(len(edges) - 1)
    for a, b, _reason in invalid:
        if b < 0:
            b = edges[-1]
        a, b = max(a, edges[0]), min(b, edges[-1])
        if b <= a:
            continue
        i0 = np.searchsorted(edges, a, side="right") - 1
        i1 = np.searchsorted(edges, b, side="left") - 1
        for i in range(max(i0, 0), min(i1, len(out) - 1) + 1):
            out[i] += min(b, edges[i + 1]) - max(a, edges[i])
    return out


def bucket_metrics(res: ReplayResult, t_start: int, t_end: int, bucket_ns: int = BUCKET_NS, tick: float = 0.25,
                   price_scale: Optional[float] = None, min_coverage: float = 0.5) -> pd.DataFrame:
    """tick: the instrument's minimum price increment in points. price_scale: raw units a point; by default it
    is read from the data (raw_tick_size / tick) and only falls back to PRICE_SCALE when the data hold fewer
    than two distinct prices."""
    edges = np.arange(t_start, t_end + bucket_ns, bucket_ns, dtype=np.int64)
    nb = len(edges) - 1
    ev = res.events
    df = pd.DataFrame(dict(bucket_start_ns=edges[:-1]))
    df["bucket_start_utc"] = pd.to_datetime(edges[:-1], utc=True)
    length = np.full(nb, float(bucket_ns))
    inv = _invalid_time_in_buckets(res.invalid, edges)
    df["coverage"] = np.clip(1.0 - inv / length, 0.0, 1.0)
    # raw units of one tick, and the scale that turns the feed's mantissas into points (raw_tick_size)
    rt = raw_tick_size(ev) if len(ev) else 0
    if price_scale is None:
        price_scale = rt / tick if rt and tick else PRICE_SCALE
    df.attrs["price_scale"] = price_scale
    df.attrs["raw_units_per_tick"] = rt
    if len(ev):
        ts = ev[:, EV["ts_ns"]]
        two = _time_weighted(ts, np.ones(len(ts)), ev[:, EV["trading"]] == 1, edges)
        df["trading_frac"] = np.where(two[1] > 0, two[1] / length, 0.0)
        both = _valid_mask(ev)
        bp, ask_px, bid_px, mid = ev[:, EV["spread"]], ev[:, EV["ask_px"]], ev[:, EV["bid_px"]], ev[:, EV["mid"]]
        scale = price_scale
        spread_bp = np.where(both, bp.astype(np.float64) / np.maximum(mid, 1) * 1e4, 0.0)
        n, d = _time_weighted(ts, spread_bp, both, edges)
        df["spread_bp"] = np.where(d > 0, n / np.maximum(d, 1), np.nan)
        st, _ = _time_weighted(ts, np.where(both, bp.astype(np.float64) / (rt if rt else scale * tick), 0.0), both, edges)
        df["spread_ticks"] = np.where(d > 0, st / np.maximum(d, 1), np.nan)
        bid1 = ev[:, EV["bid_sz"]].astype(np.float64)
        ask1 = ev[:, EV["ask_sz"]].astype(np.float64)
        bid5 = ev[:, EV["depth_bid"]].astype(np.float64)
        ask5 = ev[:, EV["depth_ask"]].astype(np.float64)
        has_b = (bid_px != NULL64) & (bid_px > 0)
        has_a = (ask_px != NULL64) & (ask_px > 0)
        for name, vals, m in (("depth1_bid", bid1, has_b), ("depth1_ask", ask1, has_a), ("depth5_bid", bid5, has_b), ("depth5_ask", ask5, has_a)):
            n, d = _time_weighted(ts, vals, m, edges)
            df[name] = np.where(d > 0, n / np.maximum(d, 1), np.nan)
        for name, b_, a_ in (("imbalance1", bid1, ask1), ("imbalance5", bid5, ask5)):
            imb = np.where(both & ((b_ + a_) > 0), (b_ - a_) / np.maximum(b_ + a_, 1e-12), 0.0)
            n, d = _time_weighted(ts, imb, both & ((b_ + a_) > 0), edges)
            df[name] = np.where(d > 0, n / np.maximum(d, 1), np.nan)
        # realised volatility from consecutive valid mids inside the same bucket
        bi = np.searchsorted(edges, ts, side="right") - 1
        rv = np.zeros(nb)
        idx = np.flatnonzero(both)
        if len(idx) > 1:
            m = mid[idx].astype(np.float64)
            r = np.diff(np.log(m))
            same = bi[idx[1:]] == bi[idx[:-1]]
            np.add.at(rv, bi[idx[1:]][same], r[same] ** 2)
        df["rv_bp"] = np.sqrt(rv) * 1e4
        n_ev = np.bincount(bi[(bi >= 0) & (bi < nb)], minlength=nb)[:nb]
        df["n_events"] = n_ev
    else:
        for c in ("trading_frac", "spread_bp", "spread_ticks", "depth1_bid", "depth1_ask", "depth5_bid", "depth5_ask", "imbalance1", "imbalance5", "rv_bp"):
            df[c] = np.nan
        df["n_events"] = 0
    tr = res.trades
    vol = np.zeros(nb)
    cnt = np.zeros(nb, dtype=np.int64)
    last = np.full(nb, np.nan)
    hi = np.full(nb, np.nan)
    lo = np.full(nb, np.nan)
    if len(tr):
        bi = np.searchsorted(edges, tr[:, 0], side="right") - 1
        ok = (bi >= 0) & (bi < nb)
        px = tr[:, 1].astype(np.float64) / price_scale
        np.add.at(vol, bi[ok], tr[ok, 2])
        np.add.at(cnt, bi[ok], 1)
        g = pd.DataFrame(dict(b=bi[ok], px=px[ok], order=np.arange(ok.sum()))).sort_values(["b", "order"])
        agg = g.groupby("b")["px"].agg(["last", "max", "min"])
        last[agg.index.to_numpy()] = agg["last"].to_numpy()
        hi[agg.index.to_numpy()] = agg["max"].to_numpy()
        lo[agg.index.to_numpy()] = agg["min"].to_numpy()
    df["volume"] = vol
    df["trades"] = cnt
    df["last_px"] = last
    df["high_px"] = hi
    df["low_px"] = lo
    gaps = np.zeros(nb, dtype=np.int64)
    for ts, _e, _g in res.gaps:
        i = np.searchsorted(edges, ts, side="right") - 1
        if 0 <= i < nb:
            gaps[i] += 1
    df["gaps"] = gaps
    # trade prices that do not lie on the tick grid (a settlement-price trade may): reported, not changed
    df.attrs["trades_off_tick_grid"] = int((tr[:, 1] % rt != 0).sum()) if rt and len(tr) else 0
    # hide metrics for buckets that are mostly invalid: the number would be a lie, not a finding
    hide = df["coverage"] < min_coverage
    for c in ("spread_bp", "spread_ticks", "depth1_bid", "depth1_ask", "depth5_bid", "depth5_ask", "imbalance1", "imbalance5", "rv_bp"):
        df.loc[hide, c] = np.nan
    df.attrs["tick"] = tick
    return df
