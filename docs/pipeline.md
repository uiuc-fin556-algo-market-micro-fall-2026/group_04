# CME Globex data pipeline (MDP 3.0 → order book → 5-minute buckets)

[简体中文](pipeline.zh-CN.md) | **English**

> Input: `/db_pcaps/glbx_pcaps/YYYYMMDD/dc3-glbx-a-YYYYMMDDTHHMMSS.pcap.zst` (Feed A; 7 channels multiplexed per file)
> Code: `src/mdp3/` (decode / book / metrics / sessions) + `src/pipeline/` (command line). Every number below can be
> regenerated with the commands in this file.

## 0. The 30-second version

```
pcap.zst ──extract──▶ entries/*.npz    (only the target SecurityIDs' T46/T48/T4/T30/T52 rows + per-channel gaps)
          ──build──▶  buckets/*.parquet (one row per UTC 5-minute bucket: time-weighted spread / depth / imbalance / RV /
                                        volume, plus coverage and session labels)
```

- **extract** is a numba kernel: framing and field extraction happen in one loop and only the target instruments'
  entries are materialised (1.37 M pkt/s on a laptop; 5.2 M with `--ports`). One file per process; `run_all extract` parallelises.
- **build** is pure Python book replay over the target instrument's entries only, so it is cheap. Book state carries across
  files, so **feed a trading day from its reset onward** (17:00 Chicago = 22:00/23:00 UTC on the *previous* calendar day);
  `run_all build` adds the previous evening's files as warm-up automatically.
- **Trust rules**: the book is believed only after ① the first full re-send following a ChannelReset4, ② a `J`
  (BookReset) entry, or ③ a SnapshotFullRefresh52. An RptSeq gap marks it untrusted until the next reset. Untrusted
  intervals produce no metrics, only **coverage**.

## 1. One-time setup on the VM (~5 min)

```bash
W=/student_work/jiafeng4
cd $W/repo && git pull                        # if the repo is already cloned (scripts/vm_setup.sh does it the first time)
./venv/bin/pip install -q numba zstandard     # numba ships its own LLVM; zstandard is optional (falls back to `zstd -dc`)
$W/venv/bin/python -c "from src.mdp3 import have_numba; print('numba', have_numba())"
$W/venv/bin/python -m pytest tests -q         # the test-suite, no data files needed
```

## 2. First hour: inspect, pilot, time

```bash
cd $W/repo && V=$W/venv/bin/python && nproc

# 2.1 which channels and templates a file contains (no instrument decoding, seconds)
$V -m src.pipeline.run_all inventory --root /db_pcaps/glbx_pcaps --date 20250203 --hour 1500
#   expect 55 channels for 20250203 15:00 (= UDP port - 14000; 310/318/344/382/386/360/314 among them),
#   other_ports {67: 84, 10004: 13}, channels + other_ports = packets = 50,450,837; template 46 ≈ 84 %, 47 ≈ 15 %

# 2.2 time the real decoder on one file, ES channel only
time $V -m src.pipeline.extract_file /db_pcaps/glbx_pcaps/20250203/dc3-glbx-a-20250203T150000.pcap.zst \
     --out $W/entries --sid 5002 --ports 14310
#   JSON printed: book entries, trades, gaps, MB/s. gap > 0 is normal (Feed A only); book = 0 means wrong sid or port
#   measured on the VM 2026-12-05 (commit e01635d): 98.5 s, 107 MB/s compressed, book=414580 trade=32760 gaps=0 dropped=0

# 2.3 one trading day from its reset (previous evening from 21:00 UTC + the day's 144 files)
$V -m src.pipeline.run_all extract --root /db_pcaps/glbx_pcaps --dates 20250202-20250203 --hour-from 2100 \
     --out $W/entries --sids 5002 --ports 14310 --workers $(( $(nproc) - 1 ))
$V -m src.pipeline.run_all build --root /db_pcaps/glbx_pcaps --entries $W/entries --dates 20250203 \
     --contracts ESH5:5002:0.25 --out $W/buckets
#   check *.coverage.json: events / gaps / level_mismatch (must be 0) / invalid_intervals (only the pre-reset stretch)
#   2026-12-05, real data: events = 0, invalid_intervals = 1 ("cold" for the whole day), resets = snapshots = 0.
#   The capture carries no ChannelReset4, no J entry and no snapshot, so the book is never trusted. Open, see AGENTS.md §5.
```

## 3. Full run

```bash
$V -m src.pipeline.run_all extract --root /db_pcaps/glbx_pcaps --dates 20250203-20250430 \
     --out $W/entries --sids 5002 <CL sid> <ZN sid> --ports 14310 14382 14344 --workers $(( $(nproc) - 1 ))
$V -m src.pipeline.run_all build --root /db_pcaps/glbx_pcaps --entries $W/entries --dates 20250203-20250430 \
     --contracts ESH5:5002:0.25 CLH5:<sid>:0.01 ZNH5:<sid>:0.015625 --out $W/buckets
```

Throughput, measured on the VM on 2026-12-05 (192 cores, pcaps over NFS): one ES-only extract of the 10.56 GB
2025-02-03 15:00 UTC file takes 98.5 s at 107 MB/s compressed (CPU-bound in one thread); eleven such files in parallel
run at 83–93 MB/s each, about 1 GB/s in aggregate. The archive is 23.6 TB (≈61 core-hours of decoding): the full period
takes roughly 3.5–6.5 h with 24 workers, depending on where NFS stops scaling.

Without `/student_work` (it was not remounted after the 2026-12-05 reboot) the entries of the whole period do not fit
on the RAM disk, so use the bounded-space driver instead: one calendar date at a time, entries of older dates deleted
once their buckets are built, resumable (a date whose Parquet exists is skipped):

```bash
scripts/run_day_by_day.sh $W/venv/bin/python /db_pcaps/glbx_pcaps $W 20250202 20250430 \
    "ESH5:5002:0.25 ESM5:4916:0.25" --ports 14310 --workers 24      # add CL / ZN once their SecurityIDs are confirmed
```

## 4. Contract table (how to fill `--contracts SYMBOL:SECURITYID:TICK`)

| Contract | Channel (port) | SecurityID in Feb/Mar 2025 | Tick | Note |
|---|---|---|---|---|
| ES E-mini S&P | 310 → 14310 | **5002** (price-checked at 6132.5 on 02-19) | 0.25 | Jun-25 (ESM5): probably **4916** (about 55 points above 5002 on 02-03; confirm). 42005347 was wrong: not on channel 310. MES 613425 |
| CL WTI | **382 → 14382** (NYMEX crude & refined — it *is* in the capture) | TBD: inventory + price fingerprint (≈71–76 in Feb) | 0.01 | the earlier "CL is not in the data" was wrong |
| ZN 10Y / ZF 5Y | 344 → 14344 | ZF 42002219 (108.83, 1/128 tick) | 1/64 / 1/128 | ZN TBD |
| NQ / YM / RTY / BTC | 318 → 14318 | NQ 42003617, YM 42011026 | 0.25 / 1.0 | RTY is on 318's product list |

SecurityIDs are **recycled** after expiry (42003617 now belongs to an unrelated 2027 contract), so never look 2025 IDs
up in the current `secdef.dat`; the authoritative mapping is the per-day secdef that ships with the pcaps — ask the
professor. Price fingerprints cross-checked against public settlement prices are the fallback.

## 5. Known limits (the paragraph for the report)

- Feed A only: single-feed packet loss → RptSeq gaps → the rest of that day is untrusted for that instrument (coverage
  drops accordingly). An A/B-arbitrated capture would cut gaps ~50×.
- MBP10: depth beyond 10 levels is invisible; every "depth" number is within 10 levels. Implied entries (E/F) are
  excluded from outright liquidity.
- Sessions are defined in Tokyo / London / New York local cash-market time (`sessions.py`); the DST switches of
  2025-03-09 and 03-30 are handled automatically.
- RV is computed from event-to-event log mid returns ("quote RV"), which is not the same as trade-based RV.

## 6. Quality gates (how the plan's "plain sanity checks" are enforced)

| Check | Where |
|---|---|
| spreads never negative | `metrics._valid_mask` drops events with ask ≤ bid; `test_empty_side_spread_is_nan_not_negative` |
| same day, same result | no randomness, no wall-clock anywhere; `extract` JSON/npz are byte-comparable across runs |
| level_mismatch = 0 | `*.coverage.json`; > 0 means an offset or book-logic problem |
| volume at the open > lunch | on the Parquet: `df.groupby('session_name')['volume'].mean()` |
| volume reconciliation | daily sum of T48 `volume` vs CME's public daily volume for the same contract |

All of the hard ones in one command, once buckets exist:

```bash
$V scripts/sanity_check.py --parquet $W/buckets/*.parquet                   # ranges, level_mismatch, open vs lunch, coverage
$V scripts/sanity_check.py --parquet $W/buckets/ESH5_20250203.parquet --compare /path/to/rerun.parquet   # determinism
```

## 7. Files

| File | Role |
|---|---|
| `src/mdp3/schema.py` | offsets derived from the official templates XML (embedded v13 copy; a test asserts they agree) |
| `src/mdp3/extract.py` | numba framing/extraction kernel + streaming pcap(.zst) reader + inventory |
| `src/mdp3/book.py` | MBP book replay, RptSeq/MsgSeq gaps, reset/snapshot recovery, coverage |
| `src/mdp3/metrics.py` | 5-minute buckets: time-weighted spread/depth/imbalance, RV, volume |
| `src/mdp3/sessions.py` | session labels (DST-safe) + Globex maintenance-halt flag |
| `src/mdp3/synth.py` | synthetic encoder (tests; also the minimal reference implementation of the protocol) |
| `src/pipeline/*.py` | `extract_file` / `inventory` / `build_buckets` / `run_all` |
