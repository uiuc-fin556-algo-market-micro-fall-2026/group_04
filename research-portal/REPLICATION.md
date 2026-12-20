# REPLICATION.md — FIN 556 Commodity Research Portal

> For teammates and their AI coding agents (Codex, Claude Code, Cursor, ...). Read this top to bottom once;
> then follow **Option A** to view the portal in about a minute, or **Option B** to regenerate the CME data
> yourself from the raw captures on the UIUC lab VM. Every command is meant to be copy-pasteable.

## 1. Quick overview

`research-portal/` is a static, local research portal for Winston's FIN 556 final presentation. It compares six
China–CME commodity pairs over **February–April 2025**:

| Key | China | CME Group |
|---|---|---|
| gold | AU.SHF (SHFE) | GC (COMEX) |
| silver | AG.SHF (SHFE) | SI (COMEX) |
| copper | CU.SHF (SHFE) | HG (COMEX) |
| crude | SC.INE (INE) | CL (NYMEX) |
| soybeans | A.DCE (DCE) | ZS (CBOT) |
| soymeal | M.DCE (DCE) | ZM (CBOT) |

Five views (tabs): **Executive Signal Matrix**, **01 CME Contract-Size Ladder**, **02 Cross-Market Futures**,
**03 Options & Volatility**, **04 Intraday Liquidity Clocks** (ES vs BTC, from Jiafeng (Jeff) Li's 5-minute buckets).

A live **6-theme switcher** sits in the header: **Desk** (default, id `bloomberg`), **Editorial**, **Swiss**,
**Koyfin**, **Memo**, **Claude**. Open a theme directly with the query parameter, e.g.
`http://127.0.0.1:8556/?theme=swiss` (ids: `bloomberg`, `editorial`, `swiss`, `koyfin`, `memo`, `claude`).
The choice is remembered in browser storage.

On **02 Cross-Market Futures** ("Settlement price overlay") and **03 Options & Volatility** ("ATM implied and realized volatility"),
an **ⓘ** button next to the chart title explains the missing CME dates (Feb 17, Apr 4, Apr 7–9, Apr 18, Apr 30)
on hover or keyboard focus; Esc closes it. Gaps stay broken in the lines (`connectgaps: false`).

Layout:

```
research-portal/
├── README.md                 portal overview (points here)
├── REPLICATION.md            this file
├── VM_DATA_SCHEMAS.md        handoff schema for cme_ladder / cme_futures / cme_options JSON
├── BUILD_LOG.md              build notes
├── run_portal.sh             serves portal/ on http://127.0.0.1:8556 (path-independent)
├── portal/                   static site: index.html, app.js, styles.css, data/*.json (what the browser loads)
├── pipeline/                 China fetch + analytics + merge of VM drop-in JSON into portal/data
├── data/vm_dropin/           aggregated CME JSON inputs: cme_futures.json, cme_options.json, cme_ladder.json
├── tests/                    test_pipeline.py (unittest), portal_smoke.cjs (Node)
└── vm_extractors/            CME extraction code that ran on the UIUC VM
    ├── run.py                driver: builds ./fast, scans the slices in slices.txt, then builds the JSON
    ├── read.c, stream.h, decode.h   C reader: zstd pcap -> text lines (definitions, stats, trades, opens)
    ├── data.py               weekly instrument definitions (templates 54/55) -> cache/<sunday>.def
    ├── build.py              daily stats -> out/cme_futures.json, out/cme_options.json
    ├── model.py              Black-76 pricing, IV bisection, smile interpolation
    ├── slices.txt            396 calibrated (UTC chunk, seconds|stats) slices for Feb–Apr 2025
    ├── test_portal.py        6 unit/schema tests for the extractor and its JSON output
    └── EXTRACTION_SUMMARY.md methodology, coverage, spot checks from the original VM run
```

Data already included (small aggregated daily summaries, no ticks):

| File | Size | Content |
|---|---:|---|
| `data/vm_dropin/cme_futures.json` | ~43 KB | CME daily dominant-contract settle/open/close, cleared volume, OI; 6 commodities × 57 dates |
| `data/vm_dropin/cme_options.json` | ~842 KB | CME daily ATM IV, RV20, skew buckets, term structure, totals; 6 × 57 |
| `data/vm_dropin/cme_ladder.json` = `portal/data/cme_ladder.json` | ~5 KB | Module 01 five matched contract pairs, 2025-02-04 |
| `portal/data/yicheng_study.json` | ~37 KB | Module 01 60-day study: 21 ladders, written by `research/ladders/paper/build/make_portal.py` |
| `portal/data/futures.json`, `portal/data/options.json`, `portal/data/manifest.json` | ~0.6 MB, ~3.4 MB, ~2 KB | merged China + CME portal reports the browser reads |

## 2. Hard rules for agents (non-negotiable)

These add to the repo-wide rules in the root [`AGENTS.md`](../AGENTS.md). If they conflict, the stricter one wins.

1. **CME Group data comes only from `/db_pcaps/` on the lab VM** (`/db_pcaps/glbx_pcaps/YYYYMMDD/dc3-glbx-a-YYYYMMDDTHHMMSS.pcap.zst`).
   Do not use Databento API keys or any other external CME vendor or SDK for CME data.
2. **Never commit, push, upload or copy raw PCAPs or derived tick/packet-level data** (decoded caches, `cache/`,
   `.px`, `.gz`, `.def`, entries, Parquet, CSV of quotes/trades) off the VM or into git. Only code, docs, tests and
   small aggregated summary JSON (< 5 MB each) may leave the VM.
3. **No secrets in files**: no API keys, tokens, passwords or `.env`. The portal itself needs none.
4. **Work under `/student_work/<netid>/`**, not `/home/<netid>/` (`/home` has a small quota, ~2 GB free for some
   accounts). Delete temporary transfer files afterwards.
5. **Be polite on the shared VM**: run long jobs with `nice -n 10` and at most 4–6 workers (`run.py` uses 5).
6. **Do not push to `main`**; use a feature branch and a pull request. Do not edit generated JSON by hand.

## 3. Option A — Instant serve (pre-merged data is included)

No data access, Python packages or network fetch needed. Python 3 standard library only. The page loads
Plotly 2.35.2 from its CDN, so the browser needs internet access for the charts.

On the VM (after `git clone` / `git pull` of this branch):

```bash
cd research-portal
./run_portal.sh            # prints http://127.0.0.1:8556 ; PORT=9000 ./run_portal.sh to change the port
```

To view it from your own computer, the lab VM is reached through Guacamole (`vpn2.fintech.illinois.edu/guacamole`),
so use the browser inside your Guacamole session, or open `portal/index.html` through a local static server on your
laptop after cloning the repo there (the portal is static; `python3 -m http.server 8556 --directory research-portal/portal`
from the repo root works on a laptop too). Do not set up reverse or SSH tunnels out of the VM (AGENTS.md red line 3).

## 4. Option B — Full end-to-end replication from `/db_pcaps/` on the UIUC VM

### B1. Environment (VM)

```bash
export NETID=<netid>                          # your VM user
mkdir -p /student_work/$NETID && cd /student_work/$NETID
git clone https://github.com/uiuc-fin556-algo-market-micro-fall-2026/group_04.git   # or: git pull
cd group_04 && git checkout main
python3 -m venv /student_work/$NETID/venv
/student_work/$NETID/venv/bin/pip install -r requirements.txt scipy tushare   # pandas, numpy, pyarrow, pytest, scipy; tushare only for a China refresh
gcc --version && ls /usr/lib*/libzstd* /usr/lib/*-linux-gnu/libzstd* 2>/dev/null   # need gcc + libzstd (runtime)
```

### B2. Re-run the CME extraction

The extractor expects its files in `src/` and runs from its working directory. It reads
`/db_pcaps/glbx_pcaps/` read-only and writes `cache/` and `out/` next to itself.

```bash
mkdir -p /student_work/$NETID/cme_futopt && cd /student_work/$NETID/cme_futopt
cp -r /student_work/$NETID/group_04/research-portal/vm_extractors src
nice -n 10 /student_work/$NETID/venv/bin/python -B src/run.py          # compiles ./fast with gcc, scans 396 slices with 5 workers
ls -l out/cme_futures.json out/cme_options.json                        # expect ~42,957 and ~841,858 bytes
nice -n 10 /student_work/$NETID/venv/bin/python -B src/test_portal.py -v   # 6 tests (needs ./fast built and out/*.json)
rm -rf cache                                                            # disposable decoded cache (~600 MB); never copy it off the VM
```

Notes:
- `src/run.py` raises its own niceness to 10 and uses `ThreadPoolExecutor(5)`. Slices already in `cache/` are skipped, so a
  rerun resumes.
- `python -B src/build.py sample` builds only 2025-02-04 for a quick check; `python -B src/build.py audit` prints per-date counts.
- The original calibrated run took roughly 50 minutes including discovery; the scan itself is much shorter because many
  slices read only a 12-second prefix.
- Original run results: all 6 extractor tests passed (under `unittest`; pytest was not installed on the VM).

### B3. Load the shared China caches (VM) and merge into the portal

**China inputs are required for the merge and are not in the repo** (Parquet is blocked by `.gitignore` and the data guard).
On the UIUC lab VM, a shared read-only copy of all five caches (~3.2 MB total) is hosted at `/student_work/ziw5/china_raw/`:

- `china_futures.parquet`
- `china_fut_mapping.parquet`
- `china_options_daily.parquet`
- `china_options_basic.parquet`
- `fx_usdcny.parquet`

Copy (or symlink) them into `research-portal/data/raw/` before running the merge — no `TUSHARE_TOKEN` is needed:

```bash
cd /student_work/$NETID/group_04/research-portal
mkdir -p data/raw
cp /student_work/ziw5/china_raw/*.parquet data/raw/                    # or: ln -sfn /student_work/ziw5/china_raw data/raw
cp /student_work/$NETID/cme_futopt/out/cme_futures.json /student_work/$NETID/cme_futopt/out/cme_options.json data/vm_dropin/
/student_work/$NETID/venv/bin/python -m pipeline.merge_vm_data          # rebuilds the merged reports and manifest
```

Note: `/student_work` on the VM is not guaranteed to persist across reboots (see `docs/decisions.md` D14). If `/student_work/ziw5/china_raw/` is missing after a reboot, ask Winston to restore it, or regenerate the five caches with `TUSHARE_TOKEN=... python -m pipeline.fetch_china` (set in your shell environment only, never written to a file). Without `data/raw/*.parquet` the merge stops with a missing-file error; Option A still works because the merged `portal/data/` is committed.

### Refresh only the cross-market comparisons

From `research-portal/`, run `python3 -m pipeline.merge_vm_data --cross-only` to reuse the published China series and the two complete VM drop-ins. This rewrites the cross-market sections of `futures.json` and `options.json`. The local series, ladder and clocks are unchanged.

Both comparisons retain all 60 China sessions. The six unmatched dates (Feb 17, Apr 7–9, Apr 18 and Apr 30) have null US values. Rolling basis and IV z-scores use 20 matched observations. ECB USD/CNY is carried forward across publication holidays. This carry applies only to FX. Basis and RV20 use settlement prices. Copper ex-VAT basis divides the China USD price by 1.13 before subtracting COMEX. Compare soybean and meal spreads with caution because specifications and roll schedules differ.

Opening-gap regressions use observed closes and opens. The China close-to-close signal on date t is compared with log(next CME session open / CME close on t). The same-date Globex open preceded the China day session. Black-76 assumes continuous rates of 2.0% in China and 4.25% in the US.

### Module 01 · CME contract-size ladder

**Yicheng Yang’s 60-day study.** F2 reads `portal/data/yicheng_study.json` independently of the VM merge and manifest.
The study includes the **Who leads** scatter, which plots the small contract's information share against its trading share,
with same-tick and coarser-tick pairs marked separately. The file is written from the aggregated results committed under `research/ladders/paper/` (tables/ and results/, no VM
access needed); every number in it, including those inside sentences, comes from those files. From the repository root:

```bash
cd research/ladders/paper
python3 build/make_tables.py && python3 build/make_portal.py
```

The second command reproduces the committed file byte for byte. The VM runs behind those results are
`research/ladders/pipeline/scripts/stage7.sh` and `stage8.sh` (see `research/ladders/README.md`). The team extractor
below rebuilds only the five-pair drill-down. If the study file is unavailable, the drill-down still works.

**Team VECM drill-down.** The partial 2025-02-04 session covers Gold GCJ5/MGCJ5, Silver SIH5/SILH5, Copper HGH5/MHGH5
and Crude CLH5/MCLH5 (Full/Micro), plus Soybeans ZSH5/XKH5 (Full/Mini).
The 2025-02-02 CME definitions showed no mini or micro for Soymeal (ZM). XK is mini soybean.

From `research-portal/` on fin556btvmcli, use Python 3, bash, zstd, bc and the existing built
tools and analysis scripts in `/student_work/ziw5/cme-ladder-price-discovery/pipeline`.
The extractor needs writable scratch space under `/student_work/ziw5`.

```bash
python3 vm_extractors/extract_cme_ladder.py --workers 12 --out /student_work/ziw5/f2_results
```

Copy only the resulting `cme_ladder.json` into `data/vm_dropin/` and run the portal rebuild.
Compare its manifest coverage with `manifest_vm_coverage_cme_ladder.json` in the results directory.
See [the extraction notes](vm_extractors/CME_LADDER_EXTRACTION.md) for session boundaries,
unresolved updates, crossed books and the sensitivity of the thin XK estimates.

### B3b. Rebuild the 04 Liquidity Clocks summary (VM, optional)

`portal/data/liquidity_clocks.json` (~434 KB) is committed, so Option A already shows the tab. To rebuild it on the
UIUC lab VM from Jiafeng (Jeff) Li's bucket outputs (read-only inputs):

| Input under `/student_work/jiafeng4/buckets/` | Content |
|---|---|
| `ES_20250203_20250430.parquet` | ES 5-minute buckets, symbols `ES_front`, `ESH5`, `ESM5` (front rolls ESH5 -> ESM5 on UTC date 2025-03-17) |
| `one/S42078358.parquet` | BTC February 2025 front contract (SecurityID 42078358); use rows with symbol `S42078358_front` (the `S42078358` rows are the same buckets stored twice) |
| `session_means_ES.csv`, `session_means_BTC_Feb.csv` | Jeff's session means (asia, europe, europe+us, us), copied verbatim into the JSON |
| `session_table_ES.csv`, `session_table_BTC_Feb.csv` | Jeff's D21 session tables (asia, europe, us = whole US cash session 08:30-15:00 CT (New York 09:30-16:00)), copied verbatim into the JSON when present |

```bash
cd /student_work/$NETID/group_04/research-portal
mkdir -p /student_work/$NETID/liqclock
# needs pandas + pyarrow (pip install pandas pyarrow into your venv if missing)
nice -n 10 /student_work/$NETID/venv/bin/python vm_extractors/extract_liquidity_clocks.py \
    --buckets /student_work/jiafeng4/buckets --out /student_work/$NETID/liqclock/liquidity_clocks.json
cp /student_work/$NETID/liqclock/liquidity_clocks.json portal/data/liquidity_clocks.json
```

The script bins each bucket by the Chicago local time of `bucket_start_utc` (America/Chicago, DST-aware across the
2025-03-09 US spring-forward) into 288 five-minute bins and writes, per series and bin, the modal `session_name`,
bucket/day counts, mean coverage, and mean/median/P25/P75 of the eight metrics over buckets with a trusted book only (coverage >= 0.5, Jeff's D21 fix of 2026-12-19; volume stays 0 in untrusted buckets, so counting them biased the volume clock low) (`spread_bp`, `spread_ticks`,
`depth1_bid`, `depth5_bid`, `depth5_ask`, `imbalance5`, `rv_bp`, `volume`). It also stores the session-means tables,
a per-UTC-date summary, and checks that Jeff's session means are reproduced from the buckets (printed as
`session_means_check_max_abs_diff`). Only this aggregated JSON may leave the VM; never copy the Parquet/CSV inputs
off the VM or into git. If `/student_work/jiafeng4/buckets/` is not readable for your account, ask Jeff for access.

### B4. Test and serve

```bash
cd /student_work/$NETID/group_04/research-portal
/student_work/$NETID/venv/bin/python -m unittest discover -s tests -v   # 13 tests, synthetic data only
node tests/portal_smoke.cjs                                              # optional, needs Node
./run_portal.sh
cd .. && python scripts/check_no_data.py && python -m pytest tests -q     # repo data guard + team test-suite
```

## 5. Verified data coverage and caveats

Source: `/db_pcaps/glbx_pcaps/` (read-only). The inventory had 86 populated UTC dates between Feb 1 and Apr 30, 2025;
Mar 1 and Apr 8–9 were empty. Details and spot checks: [`vm_extractors/EXTRACTION_SUMMARY.md`](vm_extractors/EXTRACTION_SUMMARY.md).

- **57 CME trading dates per commodity**, 2025-02-03 → 2025-04-29, in both `cme_futures.json` and `cme_options.json`.
  **54** of them align with China sessions in the merged portal cross-market series (all six commodities).
- **Excluded dates**: Apr 7 and Apr 30 (archive lacks the next-day volume/OI reports); Feb 17 and Apr 18 (no distinct
  qualifying settlement); Apr 8–9 (no captures). Weekends are not trading dates.
- **Partial dates**: Apr 4 capture ends at 10:00 UTC — settlement and activity were recovered from Sunday rebroadcasts,
  but the last trade at the close is unavailable. Apr 10 opens for metals and crude fall in the missing Apr 9 evening
  capture. Feb 18 metals and crude use the Sunday session open. Missing prices are omitted, not filled:
  opens present on 56/57 dates (soybeans/soymeal 57/57), closes on 56/57.
- **RV20** is available on **37** dates per commodity (needs 21 settlements); the first 20 rows are `null`.
- ATM IV ranges (from the extraction summary): gold 13.84–24.93%, silver 25.95–36.69%, copper 20.67–39.12%,
  crude 24.10–46.19%, soybeans 13.13–21.06%, soymeal 15.21–30.50%.
- **Scope today**: Modules 02–03 carry the daily CME futures (settle/open/close, volume, OI) and options
  (ATM IV, skew, term structure, volume, OI) for all six commodities. Module 01 combines Yang’s 60-day study with five team pairs for the partial 2025-02-04 session.
- Method caveats: closes are the last observed trade before the session end, not official closing marks; volume/OI are
  received cleared reports, possibly preliminary; weekly definition broadcasts can miss strikes added mid-week; option
  totals describe mapped families; Black-76 uses 4.25% continuous discounting and calendar DTE/365; rolls and missing
  days are not adjusted in RV.
