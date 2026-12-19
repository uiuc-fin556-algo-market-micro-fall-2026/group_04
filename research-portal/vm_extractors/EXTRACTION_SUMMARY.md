# CME daily extract for FIN 556

## Coverage

The source is the read-only local Globex archive under `/db_pcaps/glbx_pcaps/`. The inventory contained 86 populated UTC dates between February 1 and April 30, 2025. March 1 and April 8–9 were empty. The extractor selected slices by session and report timing. It did not rebuild books or read every packet on every date.

All six markets had 59 dates with settlements. The portal files include the 57 dates with matched volume and open interest. Weekends are excluded as trading dates. February 17 and April 18 had no distinct qualifying settlement. April 8–9 lack captures. The archive lacks the next-day reports for April 7 and April 30, so both dates are excluded from both files. April 4 ends at 10:00 UTC. Sunday rebroadcasts recovered settlement and activity, but the last trade at the close remains unavailable. April 10 metals and crude opens fall in the absent April 9 evening capture. Missing prices are omitted. February 18 metals and crude use the Sunday session open because the holiday session continued into Tuesday without a fresh opening statistic on Monday evening.

| Commodity | Futures | Opens | Closes | Options | ATM IV | RV | Settlement range | ATM IV range |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| gold | 57 | 56 | 56 | 57 | 57 | 37 | 2848.5–3425.3 | 13.84%–24.93% |
| silver | 57 | 56 | 56 | 57 | 57 | 37 | 29.23–35.083 | 25.95%–36.69% |
| copper | 57 | 56 | 56 | 57 | 57 | 37 | 4.3055–5.243 | 20.67%–39.12% |
| crude | 57 | 56 | 56 | 57 | 57 | 37 | 59.63–73.16 | 24.10%–46.19% |
| soybeans | 57 | 57 | 56 | 57 | 57 | 37 | 9.77–10.75 | 13.13%–21.06% |
| soymeal | 57 | 57 | 56 | 57 | 57 | 37 | 283.1–314.0 | 15.21%–30.50% |

## Method and limitations

* The local ladder pipeline supplied the XML schema and layout reference. The C reader uses libzstd, Ethernet/IPv4/UDP and little-endian SBE message lengths, acting block lengths and group dimensions. No external market sources were used. The February 4 incremental probe found spread definitions (56), with no complete 54/55 set and no 52 snapshot. Sunday definition broadcasts provided 54 and 55, including February 2 at 13:30–13:40 UTC. IDs are joined within the corresponding week because they can be reused. Weekly coverage can miss strikes added during the week. Option totals describe mapped families, not every derivative on the exchange.
* Futures and options respectively use ports 14360/14361 for metals, 14382/14383 for crude, 14340/14341 for grains. Outrights require the exact asset, month letter and year digit. Selection maximizes reported OI with cleared volume as tie breaker. Gold includes OG, OG1–OG4 and G1–G5 weekday series with M, R, T or W suffixes observed in group OG. Other options use SO, HXE, LO, OZS and OZM. Strike and underlying come from template 55 and its underlying group. Event 7 gives the expiration date.
* Daily statistics (49) entry 6 was broadly retransmitted at 22:30 UTC before US DST and 21:30 after March 9. B and C are cleared volume and OI matched by TradingReferenceDate, often the next UTC morning near 02:30 or 01:30 respectively, sometimes later or on Sunday. These are received reports, potentially preliminary. Counts are per ID, never sums of repeated broadcasts. Volume (37) is a separate electronic measure.
* Session statistics (51, type 4) or first trade (48) supply opens. The preceding evening at 23:00 UTC and same-day 01:00 for grains move one hour earlier with DST. Typically 12 seconds suffice. Copper required longer reads. Closes use the last observed trade in the ten minutes before 22:00 UTC for metals and crude and 19:20 for grains, also shifted earlier with DST. These are trade observations, not official closing marks.
* PRICE9 and PRICENULL9 use 10⁻⁹. Apply the definition display factor to raw prices, then divide ZS and OZS by 100. Futures factors for GC/SI/HG/CL/ZS/ZM are 0.1/0.001/0.0001/0.01/1/0.1. Premium factors in the same order are 0.01/0.001/0.0001/0.01/1/0.01. Decoded strikes for GC and ZM use dollars directly. Divide SI, HG, CL and ZS strikes by 100. Units are USD per troy ounce, troy ounce, pound, barrel, bushel and short ton respectively.
* Black-76 uses settlement premiums and the option-specific underlying settlement, continuous 4.25% discounting and calendar DTE/365. The solver bisects on (0,5) for OTM puts below F and calls at or above F. Linear interpolation in K/F uses no extrapolation. The first choice maximizes expiry volume, then OI, then favors shorter DTE, requiring seven days, four usable strikes and ATM coverage. Terms include mapped active expiries from seven days with settlements or activity. Daily counts include shorter maturities. Volatilities are decimals. RV uses the sample standard deviation of 20 log returns times √252, so 21 included settlements are required. Rolls and missing days are not adjusted.

## Spot checks

| Date | Contract | Open | Last | Settle | Cleared volume | OI | ATM IV |
|---|---|---:|---:|---:|---:|---:|---:|
| 2025-02-04 | GCJ5 | 2850.4 | 2874.2 | 2875.8 | 145862 | 409151 | 16.29% |
| 2025-02-04 | SIH5 | 32.54 | 32.88 | 33.022 | 61869 | 121421 | 32.05% |
| 2025-02-04 | HGH5 | 4.332 | 4.3625 | 4.3535 | 44125 | 101400 | 20.67% |
| 2025-02-04 | CLH5 | 72.35 | 72.75 | 72.7 | 452961 | 276881 | 30.09% |
| 2025-02-04 | ZSH5 | 10.575 | 10.7525 | 10.75 | 182908 | 318346 | 21.06% |
| 2025-02-04 | ZMH5 | 304.0 | 313.8 | 314.0 | 88954 | 194873 | 30.50% |
| 2025-03-12 | GCJ5 | 2922.3 | 2943.4 | 2946.8 | 209823 | 272697 | 15.41% |
| 2025-03-12 | SIK5 | 33.375 | 33.725 | 33.743 | 57663 | 121560 | 28.66% |
| 2025-03-12 | HGK5 | 4.7935 | 4.8415 | 4.8495 | 54550 | 127625 | 24.65% |
| 2025-03-12 | CLK5 | 66.31 | 67.38 | 67.38 | 175049 | 254812 | 28.62% |
| 2025-03-12 | ZSK5 | 10.11 | 10.0175 | 10.005 | 130716 | 379048 | 16.68% |
| 2025-03-12 | ZMK5 | 303.0 | 300.3 | 300.2 | 63467 | 254784 | 19.61% |
| 2025-04-16 | GCM5 | 3248.4 | 3357.7 | 3346.4 | 258376 | 361946 | 22.48% |
| 2025-04-16 | SIN5 | 32.615 | 33.08 | 33.291 | 10587 | 67465 | 31.79% |
| 2025-04-16 | HGN5 | 4.6565 | 4.7345 | 4.736 | 20195 | 74231 | 33.18% |
| 2025-04-16 | CLM5 | 60.96 | 61.94 | 61.83 | 286526 | 316028 | 35.51% |
| 2025-04-16 | ZSN5 | 10.46 | 10.4925 | 10.5025 | 113328 | 318888 | 13.29% |
| 2025-04-16 | ZMN5 | 301.0 | 304.1 | 304.2 | 66125 | 259122 | 15.62% |
## February 4 channel inventory

Observed destination pairs and template IDs in the maintenance and reopening probe. A dash indicates no recognized SBE template in that sample. IDs 12, 30, 37, 39, 46–51 and 56 include heartbeats, status, volume, quote requests, book updates, trades, daily statistics, limits, session statistics and spreads. This is a sampled inventory, not a guarantee of absence elsewhere.

| Multicast destination | Template IDs |
|---|---|
| 233.72.75.53:10004 | — |
| 233.119.160.6:14200 | — |
| 233.119.160.7:14201 | — |
| 233.119.160.1:14210 | — |
| 233.119.160.2:14211 | — |
| 233.119.160.3:14212 | — |
| 233.119.160.17:14213 | — |
| 233.119.160.8:14230 | — |
| 233.119.160.9:14231 | — |
| 233.119.160.10:14232 | — |
| 233.119.160.11:14233 | — |
| 233.119.160.12:14234 | — |
| 233.119.160.18:14251 | — |
| 233.119.160.19:14252 | — |
| 233.119.160.20:14253 | — |
| 233.119.160.21:14254 | — |
| 233.119.160.28:14261 | — |
| 224.0.31.1:14310 | 12, 30, 37, 46, 47, 48, 49, 50, 51 |
| 224.0.31.2:14311 | 12, 30, 37, 46, 47, 48, 49, 50, 51 |
| 224.0.31.3:14312 | 12, 30, 37, 46, 47, 48, 49, 50, 51 |
| 224.0.31.4:14313 | 12, 30, 39, 46, 47, 49, 50, 51, 56 |
| 224.0.31.5:14314 | 12, 30, 37, 46, 47, 48, 49, 50, 51 |
| 224.0.31.6:14315 | 12 |
| 224.0.31.7:14316 | 12, 30, 46, 47, 49, 50, 51 |
| 224.0.31.8:14317 | 12, 30, 39, 46, 47, 49, 50, 56 |
| 224.0.31.9:14318 | 12, 30, 37, 46, 47, 48, 49, 50, 51 |
| 224.0.31.10:14319 | 12, 30, 37, 39, 46, 47, 48, 49, 50, 51, 56 |
| 224.0.31.11:14320 | 12 |
| 224.0.31.12:14321 | 12, 30, 37, 39, 46, 47, 48, 49, 50, 51, 56 |
| 224.0.33.240:14326 | 12, 30, 37, 46, 47, 48, 49, 50, 51 |
| 224.0.33.244:14327 | 12, 30, 37, 39, 46, 47, 48, 49, 50, 51, 56 |
| 224.0.31.224:14329 | 12, 30, 46, 47, 49, 50, 51 |
| 224.0.31.64:14340 | 12, 30, 46, 47, 49, 50, 51 |
| 224.0.31.65:14341 | 12, 30, 39, 46, 47, 49, 50, 51, 56 |
| 224.0.31.66:14342 | 12, 30, 37, 46, 47, 48, 49, 50, 51 |
| 224.0.31.67:14343 | 12, 30, 46, 47, 49, 50, 51 |
| 224.0.31.68:14344 | 12, 30, 37, 46, 47, 48, 49, 50, 51 |
| 224.0.31.69:14345 | 12, 30, 37, 39, 46, 47, 48, 49, 50, 51, 56 |
| 224.0.31.70:14346 | 12, 30, 37, 39, 46, 47, 48, 49, 50, 51, 56 |
| 224.0.31.71:14348 | 12, 30, 37, 46, 47, 48, 49, 50, 51 |
| 224.0.31.192:14360 | 12, 30, 37, 46, 47, 48, 49, 50, 51 |
| 224.0.31.193:14361 | 12, 30, 37, 39, 46, 47, 48, 49, 50, 51, 56 |
| 224.0.31.128:14380 | 12, 30, 46, 49, 50 |
| 224.0.31.129:14381 | 12, 30, 46 |
| 224.0.31.130:14382 | 12, 30, 37, 46, 47, 48, 49, 50, 51, 56 |
| 224.0.31.131:14383 | 12, 30, 37, 39, 46, 47, 48, 49, 50, 51, 56 |
| 224.0.31.132:14384 | 12, 30, 37, 46, 47, 48, 49, 50, 51 |
| 224.0.31.133:14385 | 12, 30, 46, 47, 49, 50, 51 |
| 224.0.31.134:14386 | 12, 30, 37, 46, 47, 48, 49, 50, 51, 56 |
| 224.0.31.135:14387 | 12, 30, 39, 46, 47, 49, 50, 51, 56 |
| 224.0.33.64:14430 | 12, 46 |
| 224.0.33.65:14431 | 12 |
| 224.0.33.80:14440 | 12, 30, 37, 46, 47, 48, 49, 50, 51 |
| 224.0.33.81:14441 | 12, 30, 46 |
| 224.0.33.112:14460 | 12, 30, 46, 47, 49, 50, 51 |
| 224.0.33.113:14461 | 12, 30, 46, 49, 50 |

## Execution and verification

Work began around 02:02 UTC on the VM. The first complete merge finished at 02:45, with the final validation and opening-window corrections around 02:54. Elapsed time including discovery and rechecks was approximately 52 minutes. The jobs ran with nice -n 10 and at most six concurrent slice workers. The calibrated rerun uses five workers and 396 selected slices, many with only a 12-second prefix. The original discovery also probed Saturday and additional overnight slices. On February 4, the 22:30 settlement pass took 5.16 seconds, the grain closing pass 68.42 seconds and the metals/energy closing pass 13.08 seconds. The February 5 02:30 batch for February 4 took 12.85 seconds. Shared storage throughput varied.

Two exploratory workers overlapped on April 2. One redundant temporary rename failed after the other worker finished. An independent decode of that closing slice matched the cache byte for byte. The consolidated rerun schedules each slice once. Rechecking the opening windows also removed trades from unrelated sessions. Extended silver and copper scans recovered delayed opens. The final option data matched the repeat build byte for byte.

Peak working files occupied about 1 GiB including roughly 633 MiB of disposable cache and 390 MiB of probe extracts. Those intermediates were removed. Output sizes are 42,957 bytes for futures and 841,858 bytes for options. JSON contains finite numbers only. Checks covered required fields, sorted distinct dates, price bands, integer counts, exact bucket keys, maturity arithmetic, minimum DTE, term ordering and observed gaps. All six pytest-compatible tests passed under unittest. Pytest was unavailable and the VM could not install it. VM_DATA_SCHEMAS.md was not present in the accessible project tree, so schema checks use the supplied portal specification.

Run from the project root. The rerun rebuilds the reader and cache, then writes both JSON files.

```bash
nice -n 10 ../venv/bin/python -B src/run.py
nice -n 10 ../venv/bin/python -B src/test_portal.py -v
```
