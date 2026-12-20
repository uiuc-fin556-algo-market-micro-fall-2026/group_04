# Liquidity clocks: Bitcoin (February 2025) against ES (February–April 2025)

[简体中文](results_liquidity_clocks.zh-CN.md) | **English**

What was built, the commands that give every number, and the session tables that the talks and the research portal
use. The bucket tables stay on the lab VM (D7). The numbers below were produced on 2026-12-19 with the commands of §2
at commit 2689049 and brought back as files.

## 1. Inputs

| Series | Contract | SecurityID · channel | Dates | Table on the VM, under `/student_work/jiafeng4/buckets/` |
|---|---|---|---|---|
| Bitcoin, front month | the February 2025 contract | 42078358 · 318 | 2025-02-03 to 02-28: 23 trading days (20 weekdays and the Sunday evening opens) | `one/S42078358.parquet`, symbol `S42078358_front` |
| ES, front month | ESH5 up to 2025-03-16, ESM5 from 03-17 (roll by volume, D19) | 5002 and 4916 · 310 | 2025-02-03 to 04-30; no captures on 04-08 and 04-09; 60 weekdays with a trusted book | `ES_20250203_20250430.parquet`, symbol `ES_front` |

- One tick of the Bitcoin contract is 5 US dollars and one of ES 0.25 index points; both are read from the data (D20).
- The Bitcoin contract is identified by its volume - the most traded Bitcoin contract of February 2025 - not
  against the per-day secdef: ask the professor before the name goes into the report. 42140314, listed as "Bitcoin"
  in `AGENTS.md`, traded many times the volume of 42078358 in February, so it is a different Bitcoin contract by
  its volume; it is not used here.

## 2. Commands, on the VM, in a checkout of this repo

```bash
python scripts/session_table.py --parquet $W/buckets/one/S42078358.parquet --symbol S42078358_front --markdown
python scripts/session_table.py --parquet $W/buckets/ES_20250203_20250430.parquet --symbol ES_front --markdown
python scripts/liquidity_clock_figures.py --parquet $W/buckets/one/S42078358.parquet --out $W/figs_btc/S42078358 --front S42078358_front
```

The first two print the tables of §3. The third draws the figures of §4, and writes `session_means.csv` (per session
label) and `session_table.csv` (the three cash sessions). The buckets themselves come from the runbook in
`docs/pipeline.md` § 3: `run_all extract` on channel 318 for the Bitcoin SecurityIDs, `run_all build`, then
`front_month.py`. The Bitcoin contracts were built one per process to bound the memory of the shared VM.

## 3. The session tables

Means (and medians) over the buckets whose book was trusted for at least half of the time (D21); the first row is the
number of such buckets. Asia = Tokyo 09:00–15:00, Europe = London from 08:00 local until New York opens,
US = 08:30–15:00 CT (New York 09:30–16:00). In the two data columns the three sessions are given as Asia · Europe · US.

| Metric, mean / median | Bitcoin: Asia · Europe · US | ES: Asia · Europe · US |
|---|---|---|
| buckets with a trusted book | 1,440 · 1,560 · 1,560 | 4,320 · 4,460 · 4,602 |
| Traded volume, contracts per 5 min | 15.3 / 7.0 · 17.3 / 8.0 · 59.2 / 39.5 | 739.8 / 489.5 · 2,334.2 / 1,576.5 · 16,927.1 / 13,675.5 |
| Effective spread, basis points of mid | 5.783 / 5.411 · 5.673 / 5.377 · 5.216 / 5.033 | 0.543 / 0.491 · 0.536 / 0.496 · 0.477 / 0.458 |
| Effective spread, ticks | 10.895 / 10.223 · 10.662 / 10.346 · 9.857 / 9.599 | 1.236 / 1.141 · 1.221 / 1.144 · 1.088 / 1.037 |
| Depth at the best bid, contracts | 1.639 / 1.539 · 1.809 / 1.705 · 1.618 / 1.568 | 9.749 / 8.583 · 11.705 / 10.279 · 23.018 / 18.330 |
| Depth, five levels, bid side, contracts | 13.316 / 12.959 · 12.926 / 12.978 · 12.196 / 11.982 | 102.769 / 96.905 · 124.308 / 119.261 · 219.325 / 189.882 |
| Realised volatility of mid, bp per 5 min | 19.379 / 14.162 · 15.994 / 13.944 · 21.743 / 19.524 | 4.459 / 3.678 · 7.306 / 6.321 · 16.544 / 15.196 |

## 4. The Bitcoin clock

Median per time of day over the trusted buckets, Chicago time (the exchange's own clock); the thin line is the mean
coverage of all buckets.

![Bitcoin volume clock](report/figs/btc_2025-02/volume_S42078358_front.png)

![Bitcoin spread clock](report/figs/btc_2025-02/spread_bp_S42078358_front.png)

![Bitcoin realised-volatility clock](report/figs/btc_2025-02/rv_bp_S42078358_front.png)

## 5. What the tables say

- **Volume.** US hours trade 3.9 times the Asian hours for Bitcoin, 22.9 times for ES. Of the
  volume traded inside the three sessions, 85 % of ES's falls in US hours, against 65 % of Bitcoin's.
- **Spread.** US hours are 10 % tighter than Asian hours for Bitcoin and 12 % tighter for ES.
  In basis points Bitcoin costs 10.7 times ES in Asian hours and 10.9 times in US hours.
- **Volatility.** Bitcoin's quote RV is 19.4 bp per 5 minutes in Asian hours and 21.7 in US hours;
  for ES it is 4.5 against 16.5, Asian hours being 27 % of US hours.

## 6. Limits of these numbers

- Feed A only; ten levels of depth; buckets with less than half of their time under a trusted book carry no numbers.
- Bitcoin is one month, ES three. A contract of the two products is not the same size, so compare ratios, not levels.
- No captures on 2025-04-08 and 04-09: the ES sample has 60 of the 63 weekdays, and a US cash session on 59 of
  them.
- The tables built before D21 counted the shut Sunday afternoons as buckets that traded 0: their volume rows are
  lower (Bitcoin US hours 51 instead of 59). Tables and figures made before 2026-12-19 are to be regenerated.
