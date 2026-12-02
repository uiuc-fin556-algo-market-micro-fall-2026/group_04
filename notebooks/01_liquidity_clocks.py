# %% [markdown]
# # 01 · Liquidity clocks — starter notebook (layer 4)
#
# Owner: analysis lane (Mohak). Data lane (Jeff) provides: the bucket Parquet from `python -m src.pipeline.run_all build`,
# `src.data_loader.load_buckets`, and `src.analysis.liquidity_clock`.
#
# Rules (AGENTS.md): every number/figure in the report comes from a cell like the ones below; keep outputs cleared when
# committing; buckets with coverage < 0.5 already carry NaN metrics — do not fill them.

# %%
from pathlib import Path

import pandas as pd

from src.analysis.liquidity_clock import liquidity_clock, session_means
from src.data_loader import load_buckets

BUCKETS = Path("/student_work/jiafeng4/buckets")          # on the VM; locally point to a copy
FILES = sorted(BUCKETS.glob("*.parquet"))                   # e.g. ESH5_20250203_20250228.parquet
df = pd.concat([load_buckets(p) for p in FILES], ignore_index=True)
df["bucket_start_utc"] = pd.to_datetime(df["bucket_start_utc"], utc=True)
df.head()

# %% [markdown]
# ## 0 · Is the data trustworthy? (always show this first)
# - coverage by symbol and by time of day; `gaps` per day; where the invalid intervals are.
# - If coverage is low in a session, say so in the report rather than interpreting that session.

# %%
cov = df.groupby("symbol")["coverage"].agg(["mean", "min"])
gaps = df.groupby("symbol")["gaps"].sum()
display(cov.join(gaps))

# %% [markdown]
# ## 1 · Session comparison (spread, depth, imbalance, RV)
# TODO(Mohak): table of mean/median per session; simple tests (Mann–Whitney U or paired t on per-day session means;
# cluster by day, not by bucket). Expected: Asian session wider spreads and thinner depth than US cash hours.

# %%
session_means(df, "spread_bp")

# %% [markdown]
# ## 2 · Does the spread widen before or after volatility rises?
# TODO(Mohak): per bucket, cross-correlate Δspread_t with Δrv_bp_{t±k} for k = -3..+3 (15 min either side);
# report which lag has the largest correlation and whether it is stable across days and contracts.

# %%
# TODO

# %% [markdown]
# ## 3 · The liquidity clock (one figure per contract)
# Median per time of day (Chicago clock), trustworthy buckets only, sessions shaded.

# %%
fig = liquidity_clock(df, "spread_bp", smooth=3)
# fig.savefig("docs/report/figs/spread_clock.png", dpi=160, bbox_inches="tight")

# %%
fig = liquidity_clock(df, "depth5_bid", smooth=3)

# %% [markdown]
# ## 4 · Day-to-day stability
# TODO(Mohak): coefficient of variation of each session's median spread/depth across days; a calendar of the
# worst days (expect Feb 28 and Apr 2 to stand out — those windows were chosen on purpose).

# %%
# TODO
