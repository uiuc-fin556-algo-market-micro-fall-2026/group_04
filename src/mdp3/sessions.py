"""Session labels in *local cash-market* time (DST-safe), for Globex futures captured in UTC.

Why not fixed UTC hours: the Feb-Apr 2025 window spans the US switch (2026-03-09 pattern) and the UK/EU
switch two-three weeks later, so "London 08:00" is a different UTC hour for three weeks. We convert each
timestamp with zoneinfo and compare local wall-clock times.

Default definitions (configurable in ``label_sessions``):
    Asia   = Tokyo     09:00-15:00 JST
    Europe = London    08:00-16:30 (GMT/BST)
    US     = New York  09:30-16:00 (EST/EDT)
Globex itself is quoted in Chicago time: the maintenance halt 16:00-17:00 CT (Mon-Thu) and the
17:00 CT reopen that starts the next trading day are flagged too.
"""
from __future__ import annotations

from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

TOKYO = ZoneInfo("Asia/Tokyo")
LONDON = ZoneInfo("Europe/London")
NEW_YORK = ZoneInfo("America/New_York")
CHICAGO = ZoneInfo("America/Chicago")

OFF, ASIA, EUROPE, US, ASIA_EUROPE, EUROPE_US = 0, 1, 2, 3, 4, 5
SESSION_NAMES = {OFF: "off", ASIA: "asia", EUROPE: "europe", US: "us", ASIA_EUROPE: "asia+europe", EUROPE_US: "europe+us"}


def _secs(local: pd.DatetimeIndex) -> np.ndarray:
    return (local.hour * 3600 + local.minute * 60 + local.second).to_numpy()


def label_sessions(ts_ns, asia=(9 * 3600, 15 * 3600), europe=(8 * 3600, 16 * 3600 + 1800), us=(9 * 3600 + 1800, 16 * 3600)) -> pd.DataFrame:
    """One row per timestamp: session code, flags for the Globex maintenance halt and the US cash session."""
    idx = pd.to_datetime(np.asarray(ts_ns, dtype=np.int64), utc=True)
    a = _secs(idx.tz_convert(TOKYO))
    e = _secs(idx.tz_convert(LONDON))
    u = _secs(idx.tz_convert(NEW_YORK))
    c = idx.tz_convert(CHICAGO)
    cs = _secs(c)
    in_a = (a >= asia[0]) & (a < asia[1])
    in_e = (e >= europe[0]) & (e < europe[1])
    in_u = (u >= us[0]) & (u < us[1])
    code = np.where(in_a & in_e, ASIA_EUROPE, np.where(in_e & in_u, EUROPE_US, np.where(in_a, ASIA, np.where(in_e, EUROPE, np.where(in_u, US, OFF)))))
    ct = c.to_numpy()
    chicago_local = c.tz_localize(None).to_numpy().astype("datetime64[s]").astype(np.int64)
    return pd.DataFrame(dict(
        ts_ns=np.asarray(ts_ns, dtype=np.int64),
        session=code.astype(np.int8),
        session_name=[SESSION_NAMES[int(k)] for k in code],
        in_us_cash=in_u,
        maintenance_halt=(cs >= 16 * 3600) & (cs < 17 * 3600) & (c.dayofweek.to_numpy() < 4),  # Mon-Thu 16:00-17:00 CT
        chicago_local_s=chicago_local,
    ))
