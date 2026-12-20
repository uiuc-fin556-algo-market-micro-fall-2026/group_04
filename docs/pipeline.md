# CME Globex data pipeline (MDP 3.0 → order book → 5-minute buckets → liquidity clocks)

[简体中文](pipeline.zh-CN.md) | **English** (the Chinese mirror lags behind this version)

> Input: `/db_pcaps/glbx_pcaps/YYYYMMDD/dc3-glbx-a-YYYYMMDDTHHMMSS.pcap.zst` (Feed A; all 55 Globex channels multiplexed per file)
> Code: `src/mdp3/` (decode / book / metrics / sessions) + `src/pipeline/` (command line). Every number below can be
> regenerated with the commands in this file. State of 2026-12-06.

## 0. The 30-second version

```
pcap.zst ──extract──▶ entries/*.npz     (only the target SecurityIDs' T46/T48/T4/T30/T52 rows + per-channel packet gaps)
          ──build──▶  buckets/*.parquet (one row per UTC 5-minute bucket: time-weighted spread / depth / imbalance / RV /
                                         volume, plus coverage and session labels; one file per contract and date)
          ──join───▶  one table with the rolled front-month series ──▶ liquidity-clock figures, session means
```

- **extract** is a numba kernel: framing and field extraction happen in one loop and only the target instruments'
  entries are materialised. One file per process; `run_all extract` parallelises. The full ES extract of Feb–Apr 2025
  took 241 min for 12,139 files (0 failed) with 20 workers.
- **build** replays the book from the target instrument's entries. Book state carries across files, so a date is built
  from the previous evening onward (17:00 Chicago = 22:00/23:00 UTC on the previous calendar day); `run_all build`
  adds the previous evening's files as warm-up itself.
- **How the book is trusted** (`bootstrap="learn"`, the default; `docs/decisions.md` D15): the book starts empty at the
  first captured update and is trusted once, on each side, every one of the five levels has been confirmed by an
  agreeing `MDPriceLevel` since the book last lost trust and the last 100 messages in a row agreed. A disagreeing
  level, a crossed book or a lost packet drops trust and the book re-learns. Untrusted intervals produce no metrics,
  only **coverage**. This capture carries no ChannelReset4, no `J` entry and no snapshot, so the marker-based rules
  (`--bootstrap reset`) never make a book trusted in it.
- **The book keeps only the ten published levels a side** (D17), **messages are replayed in capture order** (D18) and
  **packet loss is read from the channel's packet sequence numbers, not from RptSeq** (D16).

## 1. One-time setup on the VM (~5 min)

```bash
W=/student_work/jiafeng4                  # on 2026-12-06 the workspace was /dev/shm/jf (RAM disk: lost on reboot),
cd $W/repo && git pull                    # because /student_work was not mounted after the reboot of 12-05
$W/venv/bin/pip install -q numba zstandard matplotlib
$W/venv/bin/python -m pytest tests -q     # the test-suite, no data files needed (48 passed, 1 skipped on 12-06)
```

## 2. First hour: inspect, pilot, validate

```bash
cd $W/repo && V=$W/venv/bin/python && nproc

# 2.1 which channels and templates a file contains (no instrument decoding, seconds)
$V -m src.pipeline.run_all inventory --root /db_pcaps/glbx_pcaps --date 20250203 --hour 1500
#   expect 55 channels (= UDP port - 14000; 310/318/344/382/386/360/314 among them), other_ports {67: 84, 10004: 13},
#   channels + other_ports = packets = 50,450,837; template 46 ≈ 84 %, 47 ≈ 15 %

# 2.2 time the real decoder on one file, ES channel only
time $V -m src.pipeline.extract_file /db_pcaps/glbx_pcaps/20250203/dc3-glbx-a-20250203T150000.pcap.zst \
     --out $W/entries --sid 5002 --ports 14310
#   measured on the VM 2026-12-05: 98.5 s, 107 MB/s compressed; book=414580 trade=32760 gaps=0
#   (gaps = channel packet-sequence gaps; dropped = output rows lost, should be 0; book = 0 means wrong sid or port)

# 2.3 one date: extract the previous evening and the date, then build
$V -m src.pipeline.run_all extract --root /db_pcaps/glbx_pcaps --dates 20250202-20250203 --hour-from 2100 \
     --out $W/entries --sids 5002 4916 --ports 14310 --workers $(( $(nproc) - 1 ))
$V -m src.pipeline.run_all build --root /db_pcaps/glbx_pcaps --entries $W/entries --dates 20250203 \
     --contracts ESH5:5002:0.25 ESM5:4916:0.25 --out $W/buckets
#   check *.coverage.json: level_mismatch must be 0; gaps = lost packets; invalid_intervals = stretches without a
#   trusted book; first_trusted_ts = when the book was first trusted. Measured 2026-12-06 (commit d5ebcdc):
#   ESH5 02-04: 8,763,502 events, 8,304,595 level checks, 0 disagreed, coverage 1.000 in every session.

# 2.4 before trusting a capture: how good is the learned book, and is RptSeq jumping because of loss?
$V scripts/bootstrap_sensitivity.py --entries $W/entries --root /db_pcaps/glbx_pcaps --dates 20250204 \
     --contracts ESH5:5002:0.25 ESM5:4916:0.25 --thresholds 10 100 1000 [--disagree 10]
#   per threshold K: coverage, first trust, trust losses, trades outside the prior quote (with their distance)
$V scripts/rptseq_check.py --entries $W/entries --root /db_pcaps/glbx_pcaps --dates 20250204 --contracts ESH5:5002
#   RptSeq jumps vs channel gaps: on 02-04 984,279 jumps (11.2 % of ESH5's book updates), 0 lost packets

$V scripts/sanity_check.py --parquet $W/buckets/ESH5_20250203_20250203.parquet      # hard + soft checks
```

Validated on 2026-12-06, learn mode, ten-level window (`scripts/bootstrap_sensitivity.py`, commit `d5ebcdc`):

| trading day | contract | level checks | disagreed | coverage in the sessions | trust lost after the first trust |
|---|---|---|---|---|---|
| 2025-02-04 | ESH5 | 8,304,595 | 0 | 1.000 | 0 |
| 2025-02-04 | ESM5 | 1,391,861 | 7 (all in the first second) | 1.000 | 0 |
| 2025-02-28 | ESH5 | 14,490,203 | 12 | 1.000 | 0 |
| 2025-02-28 | ESM5 | 2,601,804 | 8 | 1.000 | 0 |
| 2025-02-03 | ESH5 | 10,973,108 | 5 | 1.000 | 0 |
| 2025-02-03 | ESM5 | 2,378,098 | 103 | 1.000 | 0 |
| 2025-04-02 | ESM5 | 15,600,543 | 2 | 1.000 | once, 5 s |

## 3. Full run: extract → roll date → build the period → join → figures

```bash
# 3.1 extract the whole period for the contracts you need (resumable: existing .npz are skipped)
$V -m src.pipeline.run_all extract --root /db_pcaps/glbx_pcaps --dates 20250202-20250430 \
     --out $W/entries --sids 5002 4916 --ports 14310 --workers 24
#   measured 2026-12-06: 12,139 files, 0 failed, 241 min; entries 21 GB (RAM disk: 63 GB)

# 3.2 roll date of the pair, from the volumes of the two contracts (reads only the trade arrays, a few minutes)
$V scripts/roll_date.py --entries $W/entries --root /db_pcaps/glbx_pcaps --dates 20250203-20250430 \
     --front ESH5:5002 --next ESM5:4916 --workers 24 --out $W/buckets/daily_volumes.csv

# 3.3 build every date in parallel (one Parquet per contract and calendar date; resumable; sanity check at the end)
scripts/build_period.sh $V /db_pcaps/glbx_pcaps $W/entries $W/buckets/daily 20250203 20250430 \
     "ESH5:5002:0.25 ESM5:4916:0.25" --jobs 6
#   4-7 min for a day of ESH5 (9-16 M book messages), 1-7 min for ESM5; about 6 GB of memory at the peak of a job.
#   The script reads the memory available and lowers the number of jobs itself. Do not force more: the VM is
#   shared, and on 2026-12-06 sixteen jobs of the older replay (about 700 bytes an event) exhausted its 125 GB,
#   the desktop session went black and the builds of several dates were killed in the middle.

# 3.4 one table: both contracts plus the rolled front-month series (the roll date from 3.2)
$V scripts/front_month.py --buckets $W/buckets/daily --first 20250203 --last 20250430 --roll <ROLL DATE> \
     --contracts ESH5 ESM5 --front ES_front --out $W/buckets/ES_20250203_20250430.parquet

# 3.5 the liquidity-clock figures and the session tables
$V scripts/liquidity_clock_figures.py --parquet $W/buckets/ES_20250203_20250430.parquet --out $W/figs \
     --front ES_front --compare ESH5 ESM5
#   writes session_means.csv (per session label) and session_table.csv (three cash sessions) next to the figures;
#   the table of one symbol on its own, without drawing anything:
$V scripts/session_table.py --parquet $W/buckets/ES_20250203_20250430.parquet --symbol ES_front --markdown
```

Session statistics count a bucket only when its book was trusted for at least half of the time (D21). `bucket_metrics`
blanks the book metrics in the other buckets, but volume is a plain sum that stays 0 there: over every bucket of the
February 2025 Bitcoin contract the US-hours mean volume is 51 contracts per 5 minutes, over the trusted ones 59. The
US row of `session_table` is the whole US cash session, 08:30–15:00 CT (New York 09:30–16:00) (`in_us_cash`); the label `us` is the afternoon
only, the morning is `europe+us`.

`run_all build --dates A-B` also builds a whole range as one file (the book carries from day to day); use it only
when the entries of the range fit in memory. `scripts/run_day_by_day.sh` is the bounded-space variant that extracts
and builds one date at a time and deletes older entries (needed when the entries do not fit on the scratch disk).

Calendar-date buckets: the Parquet of date D starts with the previous evening (the warm-up), so its first buckets
repeat the last ones of D-1. `scripts/front_month.py` keeps only the buckets of D itself. The Globex trading day
(17:00–16:00 CT) is therefore split at midnight UTC; `session_name` and `maintenance_halt` label every bucket.

Throughput, measured on the VM on 2026-12-05 (192 cores, pcaps over NFS): one ES-only extract of the 10.56 GB
2025-02-03 15:00 UTC file takes 98.5 s at 107 MB/s compressed (CPU-bound in one thread); eleven such files in parallel
run at 83–93 MB/s each, about 1 GB/s in aggregate. The archive is 23.6 TB.

## 4. Contract table (how to fill `--contracts SYMBOL:SECURITYID:TICK`)

| Contract | Channel (port) | SecurityID in Feb–Apr 2025 | Tick | Note |
|---|---|---|---|---|
| ESH5 (E-mini S&P, Mar-25) | 310 → 14310 | **5002** (price-checked) | 0.25 | expired 2025-03-21: no messages afterwards |
| ESM5 (E-mini S&P, Jun-25) | 310 → 14310 | **4916** (confirmed by behaviour: the liquid contract after 03-21; not checked against a secdef) | 0.25 | **the ES series must be rolled** ESH5 → ESM5 (D19) |
| CL WTI | **382 → 14382** (NYMEX crude & refined — it *is* in the capture) | TBD: inventory + price fingerprint (≈71–76 in Feb) | 0.01 | the earlier "CL is not in the data" was wrong |
| ZN 10Y / ZF 5Y | 344 → 14344 | ZF 42002219 (108.83, 1/128 tick) | 1/64 / 1/128 | ZN TBD |
| NQ / YM / RTY / BTC | 318 → 14318 | NQ 42003617, YM 42011026 | 0.25 / 1.0 | RTY is on 318's product list |

SecurityIDs are **recycled** after expiry (42003617 now belongs to an unrelated 2027 contract), so never look 2025 IDs
up in the current `secdef.dat`; the authoritative mapping is the per-day secdef that ships with the pcaps — ask the
professor. Price fingerprints cross-checked against public settlement prices are the fallback.

## 5. Known limits (the paragraph for the report)

- **Bootstrap**: the book is learned, not received (D15). The first 25–400 messages of a day are untrusted (the
  coverage file says how many); a lost *size* change leaves no trace in the level numbers. On the four days checked
  no packet was lost on channel 310 (on 02-04 on none of the 55 channels), so the loss rule has not yet been exercised
  by real loss. Without Feed B, lost packets cannot be repaired.
- **Depth**: MBP10 publishes ten levels a side and says nothing about a level once it has fallen out of them, so the
  book keeps ten and depth beyond ten is not reconstructed. Implied entries (E/F) are excluded from outright liquidity
  (none appear in ES's T46 on the days checked).
- **Prices**: the feed's price mantissa is 1e-9 of the instrument's display unit, 0.01 index points for ES, so a
  point is 1e11 raw units and a tick of 0.25 is 25,000,000,000 (D20). The pipeline reads one tick from the data and
  records it in the coverage file. Files built before the evening of 2026-12-06 have spreads and prices a hundred
  times too large: rebuild them; `scripts/sanity_check.py` refuses them.
- **Trade prices**: 2 % (ESH5) to 14 % (ESM5) of trades print outside the quote that prevailed just before them.
  How far away is being recomputed with the right scale (the earlier "all more than 20 ticks" is withdrawn). The
  trade condition is not extracted yet.
- **Roll**: ESH5 expired on 2025-03-21. A Feb–Apr "ES" figure must say which contract each date uses.
- **Not decoded**: MBO (template 47) is on every futures channel checked, but the extractor does not decode it.
- Sessions are defined in Tokyo / London / New York local cash-market time (`sessions.py`); the DST switches of
  2025-03-09 and 03-30 are handled automatically.
- RV is computed from event-to-event log mid returns ("quote RV"), which is not the same as trade-based RV.

## 6. Quality gates (how the plan's "plain sanity checks" are enforced)

| Check | Where |
|---|---|
| spreads never negative | `metrics._valid_mask` drops events with ask ≤ bid; `test_empty_side_spread_is_nan_not_negative` |
| no spread below one tick, price scale recorded | `scripts/sanity_check.py` (hard); `tests/test_price_scale.py`. The feed's mantissa is 1e-9 of the display unit (D20) and the scale is read from the data |
| the values look right | `scripts/bucket_peek.py`: price around 6,000 for ES in February 2025, a median spread of about one tick, depth in hundreds of contracts |
| same day, same result | no randomness, no wall-clock anywhere; `sanity_check --compare` on a rerun |
| level_mismatch = 0 | `*.coverage.json`; > 0 means an offset or book-logic problem |
| the learned book agrees with the feed | `scripts/bootstrap_sensitivity.py`: level checks that disagreed, crossed books, trust losses, trades outside the prior quote |
| a bucket with < 50 % coverage has no metrics | `bucket_metrics`; `coverage` column next to every metric. Such a bucket is also left out of every session statistic, volume included (`session_means`, `session_table`, the clock curve; D21) |
| volume at the open > lunch | `scripts/sanity_check.py` (soft); on 02-04: 12,006 vs 9,010 contracts per bucket |
| volume reconciliation | daily sum of T48 `volume` vs CME's public daily volume for the same contract |

All of the hard ones in one command, once buckets exist:

```bash
$V scripts/sanity_check.py --parquet $W/buckets/*.parquet                   # ranges, level_mismatch, open vs lunch, coverage
$V scripts/sanity_check.py --parquet $W/buckets/ESH5_20250203_20250203.parquet --compare /path/to/rerun.parquet
```

## 7. Files

| File | Role |
|---|---|
| `src/mdp3/schema.py` | offsets derived from the official templates XML (embedded v13 copy; a test asserts they agree) |
| `src/mdp3/extract.py` | numba framing/extraction kernel + streaming pcap(.zst) reader + inventory |
| `src/mdp3/book.py` | MBP book replay: learn / reset bootstrap, ten-level window, packet-loss rule, capture order, coverage |
| `src/mdp3/metrics.py` | 5-minute buckets: time-weighted spread/depth/imbalance, RV, volume |
| `src/mdp3/sessions.py` | session labels (DST-safe) + Globex maintenance-halt flag |
| `src/mdp3/synth.py` | synthetic encoder (tests; also the minimal reference implementation of the protocol) |
| `src/pipeline/*.py` | `extract_file` / `inventory` / `build_buckets` / `run_all` |
| `src/analysis/liquidity_clock.py` | the clock figure; `session_means` (per session label) and `session_table` (Asia / Europe / US cash hours), trusted buckets only |
| `scripts/bootstrap_sensitivity.py`, `scripts/rptseq_check.py` | validation of the learned book and of the loss rule on real days |
| `scripts/roll_date.py`, `scripts/build_period.sh`, `scripts/front_month.py` | roll date, period build, joined table |
| `scripts/liquidity_clock_figures.py`, `scripts/session_table.py`, `scripts/sanity_check.py`, `scripts/bucket_peek.py` | figures and session tables, the session table on its own, quality gates, a look at the values |
| `docs/decisions.md` | D15–D20: bootstrap, loss rule, ten-level window, wire order, roll, price scale |
