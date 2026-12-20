# China–CME futures and options: results of Part III (February–April 2025)

*Zi Wang's track — [`research-portal/`](../research-portal/).* Six commodities that trade both at CME Group and on
China's exchanges, compared day by day on settlement prices converted at USDCNY, on overnight returns and on
options. Every number below is read from the committed portal data,
[`futures.json`](../research-portal/portal/data/futures.json) and
[`options.json`](../research-portal/portal/data/options.json), or from
[`REPLICATION.md`](../research-portal/REPLICATION.md); §6 gives a command that recomputes the tables. The
interactive views are the portal's tabs **F3 Cross-Market Futures** and **F4 Options & Volatility**.

## 1. Universe, inputs and sample window

| Commodity | China contract (exchange) | CME Group contract | China price unit | CME price unit | Note |
|---|---|---|---|---|---|
| Gold | AU.SHF (SHFE) | GC | RMB/g | USD/troy oz | — |
| Silver | AG.SHF (SHFE) | SI | RMB/kg | USD/troy oz | — |
| Copper | CU.SHF (SHFE) | HG | RMB/mt | USD/lb | China includes 13 % VAT. Divide by 1.13 for ex-VAT comparisons. |
| Crude oil | SC.INE (INE) | CL | RMB/bbl | USD/bbl | Bonded warehouse, VAT-exempt. |
| Soybeans | A.DCE (DCE) | ZS | RMB/mt | USD/bu | DCE a is domestic non-GMO versus CBOT GMO ZS. |
| Soymeal | M.DCE (DCE) | ZM | RMB/mt | USD/short ton | — |

- **CME Group side:** daily settlement, open, close, cleared volume and open interest of the dominant futures
  contract, and daily ATM implied volatility, RV20, skew, term structure and option totals, extracted on the UIUC lab
  VM from the professor's captures under `/db_pcaps/`. The dominant contract is the one with the largest reported open
  interest, cleared volume breaking ties.
- **China side:** daily Tushare futures, options and USDCNY caches, kept on the VM under
  `/student_work/ziw5/china_raw/`. China prices are converted to the CME price unit at the daily USDCNY rate
  (7.2272 to 7.3498 over the sample; ECB USD/CNY carried forward across publication holidays).
- **Window:** February–April 2025. The China series has **60 sessions, 2025-02-05 to 2025-04-30**; the CME files
  have **57 trading dates per commodity, 2025-02-03 to 2025-04-29**; **54** CME dates align with a China session for
  all six commodities.
- **China sessions without a CME value** (null US values, left as gaps in the portal): 2025-02-17, 04-07, 04-08,
  04-09, 04-18 and 04-30.
- **Why CME dates are missing or partial**, as the portal's ⓘ tooltip and the runbook explain:
  - Feb 17 and Apr 18: no distinct qualifying CME settlement.
  - Apr 7 and Apr 30: the archive lacks the next-day volume/OI reports.
  - Apr 8–9: no captures.
  - Apr 4: the capture ends at 10:00 UTC; settlement and activity were recovered from Sunday rebroadcasts, but the
    last trade at the close is unavailable. Apr 4 is a CME date with no China session in the merged series.
- Rolling basis and IV z-scores use 20 matched observations.

## 2. Cross-market futures

### 2.1 Basis

Basis = China settlement in USD minus the CME settlement, in the CME price unit; basis % = 100 × basis / CME
settlement. Means, medians and ranges are over the 54 matched dates.

| Commodity | Mean basis, % | Median | Min | Max | Median basis, USD per CME unit | Basis z-score ≥ +2 (dates) | ≤ −2 (dates) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Gold | -0.32 | -0.49 | -2.26 | +4.96 | -15.471 | 4 | 0 |
| Silver | +4.84 | +4.94 | +1.69 | +11.71 | +1.657 | 1 | 0 |
| Copper (incl. VAT) | +1.61 | +1.19 | -3.15 | +6.34 | +0.059 | 1 | 0 |
| Crude oil | +8.69 | +7.42 | +2.54 | +19.24 | +5.023 | 1 | 1 |
| Soybeans | +47.35 | +47.47 | +41.09 | +59.65 | +4.900 | 0 | 0 |
| Soymeal | +21.55 | +20.96 | +16.53 | +28.14 | +62.039 | 4 | 0 |

- **Gold tracks CME closely**: mean basis −0.32 %, between −2.26 % and +4.96 %.
- **Silver, crude oil, soybeans and soymeal settle above CME** on every matched date (their minimum basis is
  positive). The soybean level gap (mean +47.35 %) compares DCE domestic non-GMO soybeans with CBOT GMO soybeans, and
  soybean and meal spreads should be compared with caution because specifications and roll schedules differ.
- **Copper**: including China's 13 % VAT the mean basis is +1.61 %. Net of VAT, dividing the China USD price by
  1.13, the basis is negative on all 54 matched dates: mean −10.08 %, median −10.45 %, from −14.30 % to −5.89 %.
- **Basis extremes** (20-observation z-score of the basis at or beyond ±2) cluster after the 2 April tariff
  announcement: gold on 04-03, 04-17, 04-22 and 04-23; silver and crude oil on 04-03; copper on 04-10; soymeal on
  04-10, 04-11, 04-14 and 04-15. Crude oil also fell to −2 or below on 03-31.

### 2.2 Activity

Contract counts of the dominant futures contract. Mean China counts are over the 60 China sessions, mean CME counts
over the 54 matched CME dates; the ratios are China / CME on the 54 matched dates.

| Commodity | Mean China volume | Mean CME volume | Median volume ratio, China/CME | Mean China OI | Mean CME OI | Median OI ratio, China/CME |
|---|---:|---:|---:|---:|---:|---:|
| Gold | 405,399 | 200,293 | 1.78 | 159,223 | 346,471 | 0.480 |
| Silver | 706,133 | 53,011 | 11.49 | 313,153 | 105,488 | 3.282 |
| Copper | 104,133 | 49,652 | 2.12 | 177,600 | 109,899 | 1.731 |
| Crude oil | 116,035 | 263,298 | 0.41 | 25,453 | 291,809 | 0.096 |
| Soybeans | 183,804 | 126,374 | 1.39 | 174,521 | 351,953 | 0.517 |
| Soymeal | 1,852,000 | 73,401 | 22.94 | 2,151,116 | 238,637 | 8.850 |

Contract counts differ in size and trading hours across venues, so these are counts, not notional value; compare
ratios rather than levels. Crude oil is the one pair where CME trades and holds far more contracts than China (median
volume ratio 0.41, OI ratio 0.096). One China crude futures session, 2025-04-07, is flagged illiquid.

### 2.3 Overnight lead-lag

Opening-gap regressions on observed closes and opens, 50 matched observations each. **US → China:** the CME
close-to-close return predicts China's next opening gap, log(China open / previous China close). **China → US:**
China's close-to-close return on date t predicts log(next CME session open / CME close on t).

| Commodity | n | US → China: corr | slope | t | R² | sign hit rate | China → US: corr | slope | t | R² | sign hit rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Gold | 50 | 0.584 | 0.204 | 4.99 | 0.341 | 70 % | -0.290 | -0.041 | -2.10 | 0.084 | 42 % |
| Silver | 50 | 0.539 | 0.161 | 4.44 | 0.291 | 68 % | +0.071 | +0.014 | +0.49 | 0.005 | 42 % |
| Copper | 50 | 0.359 | 0.066 | 2.66 | 0.129 | 60 % | -0.031 | -0.015 | -0.22 | 0.001 | 46 % |
| Crude oil | 50 | 0.480 | 0.222 | 3.79 | 0.230 | 70 % | +0.080 | +0.009 | +0.56 | 0.006 | 42 % |
| Soybeans | 50 | 0.408 | 0.073 | 3.10 | 0.166 | 56 % | -0.243 | -0.077 | -1.74 | 0.059 | 32 % |
| Soymeal | 50 | 0.467 | 0.119 | 3.66 | 0.218 | 52 % | -0.133 | -0.045 | -0.93 | 0.018 | 36 % |

- **US → China:** positive for all six commodities, correlation 0.359 (copper) to 0.584 (gold), slope t from 2.66 to
  4.99, sign hit rate 52 % to 70 %.
- **China → US:** correlations from −0.290 (gold) to +0.080 (crude oil); no slope has t above 0.56, and gold's
  negative slope has t −2.10. Sign hit rates are 32 % to 46 %.
- News travels from CME Group to China overnight, not the other way.

## 3. Options and volatility

ATM implied volatility from Black-76 on settlement prices (continuous rates 2.0 % in China and 4.25 % in the US,
calendar DTE/365). IV difference = CME ATM IV − China ATM IV, in volatility points, over the 54 matched dates.

| Commodity | China ATM IV, mean (range) | CME ATM IV, mean (range) | IV difference CME − China, mean | range | CME higher on |
|---|---:|---:|---:|---:|---:|
| Gold | 18.78 % (12.75 % – 34.40 %) | 17.13 % (13.84 % – 24.93 %) | -1.32 | -9.85 to +3.74 | 20 of 54 |
| Silver | 24.21 % (18.56 % – 37.50 %) | 29.01 % (25.95 % – 36.19 %) | +5.51 | -1.12 to +10.00 | 53 of 54 |
| Copper | 15.25 % (10.02 % – 32.23 %) | 26.04 % (20.80 % – 39.12 %) | +11.76 | +7.84 to +17.69 | 54 of 54 |
| Crude oil | 31.12 % (22.93 % – 137.84 %) | 30.45 % (24.10 % – 46.19 %) | +2.23 | -0.46 to +8.50 | 49 of 54 |
| Soybeans | 13.55 % (10.30 % – 18.19 %) | 16.01 % (13.13 % – 19.83 %) | +2.71 | -1.46 to +7.06 | 47 of 54 |
| Soymeal | 19.62 % (15.27 % – 31.78 %) | 19.07 % (15.21 % – 27.03 %) | -0.31 | -9.78 to +3.05 | 30 of 54 |

- **Copper:** CME copper options price more volatility than China's on every one of the 54 matched dates, 7.84 to
  17.69 points higher (mean +11.76).
- **Silver, crude oil and soybeans:** CME IV is higher on most dates (53, 49 and 47 of 54).
- **Gold and soymeal:** the difference changes sign (CME higher on 20 and 30 of 54 dates; mean −1.32 and −0.31).
- **Crude oil, 2025-04-07:** China's ATM IV reaches 137.84 % on the one China crude futures session flagged illiquid, which
  lifts the China mean and range.

Option activity and strike participation (contract counts; ratios China / CME on matched dates):

| Commodity | Mean China option volume | Mean CME option volume | Median volume ratio | Mean China option OI | Mean CME option OI | Median OI ratio | China active strikes, mean |
|---|---:|---:|---:|---:|---:|---:|---:|
| Gold | 126,400 | 104,600 | 1.10 | 129,051 | 1,020,663 | 0.136 | 57.7 % |
| Silver | 395,062 | 11,590 | 31.37 | 288,628 | 116,491 | 2.583 | 50.2 % |
| Copper | 106,163 | 10,108 | 12.64 | 86,366 | 129,961 | 0.707 | 46.9 % |
| Crude oil | 72,303 | 153,591 | 0.39 | 38,140 | 2,206,317 | 0.017 | 82.0 % |
| Soybeans | 58,736 | 68,315 | 0.73 | 84,710 | 745,116 | 0.120 | 34.1 % |
| Soymeal | 494,560 | 14,604 | 29.69 | 1,062,541 | 210,197 | 5.923 | 47.7 % |

Skew and implied-versus-realised volatility, in volatility points. The 95–105 skew is IV at 0.95 moneyness minus IV
at 1.05 moneyness.

| Commodity | China 95–105 skew, mean | CME 95–105 skew, mean | China ATM IV − RV20, mean | CME ATM IV − RV20, mean |
|---|---:|---:|---:|---:|
| Gold | -0.92 | -0.28 | +4.77 | -0.69 |
| Silver | +0.55 | -1.74 | +2.27 | -5.36 |
| Copper | -0.97 | -0.55 | +0.67 | -6.48 |
| Crude oil | +3.95 | +3.52 | +1.90 | +0.49 |
| Soybeans | -1.62 | +0.43 | +1.51 | -3.19 |
| Soymeal | -2.81 | -1.72 | -1.72 | -2.86 |

The portal data contain no put/call ratios; activity is reported as totals over calls and puts, and the skew
buckets describe the shape of the smile.

**Caveats for the options comparison.** China Tushare daily summaries carry no bid/ask quotes
(`bid_ask_available` is false on every China session), so China option prices are settlement-based and execution
costs cannot be checked. Expiries and strike coverage may differ between venues: CME's first choice maximises expiry
volume, then OI, then favours shorter DTE, requiring seven days, and CME option totals describe mapped families.
Weekly CME definition broadcasts can miss strikes added mid-week. Rolls and missing days are not adjusted in RV20.

## 4. Limits of these numbers

- Daily data only: no intraday timing of the overnight transmission beyond opens and closes.
- Contract counts are not comparable in notional across venues; compare ratios and co-movement, not levels of
  volume.
- The soybean and soymeal pairs differ in specification and roll schedule between DCE and CME Group.
- CME closes are the last observed trade before the session end, not official closing marks; volume and OI are
  received cleared reports, possibly preliminary.

## 5. Where to see it

- Portal: <https://yichengyang-ethan.github.io/fin556-group4/> (F3 Cross-Market Futures, F4 Options & Volatility).
- Portal guide: [`research-portal/README.md`](../research-portal/README.md).
- Lead-lag figure of the report: [`docs/report/figs/china_us_leadlag.png`](report/figs/china_us_leadlag.png).

## 6. Reproduce

View the portal from the repository root:

```bash
bash research-portal/run_portal.sh        # then open http://127.0.0.1:8556
```

Recompute the tables of this note from the committed JSON (standard library only):

```bash
python3 - <<'PY'
import json, statistics as st
f = json.load(open('research-portal/portal/data/futures.json'))
o = json.load(open('research-portal/portal/data/options.json'))
for c in f:
    s = [x for x in f[c]['cross_market']['series'] if x.get('cme_settle_usd') is not None]
    ll = f[c]['cross_market']['lead_lag']
    d = [x['iv_diff'] for x in o[c]['cross_market']['series'] if x.get('iv_diff') is not None]
    print(c, 'matched', len(s), 'mean basis %', round(st.mean(x['basis_pct'] for x in s), 2),
          'US->China corr', round(ll['us_to_china']['corr'], 3), 't', round(ll['us_to_china']['t_stat'], 2),
          'China->US corr', round(ll['china_to_us']['corr'], 3),
          'mean IV diff, pts', round(100 * st.mean(d), 2), 'CME higher on', sum(v > 0 for v in d), 'of', len(d))
PY
```

Rebuild the portal data from `/db_pcaps/` and the China caches on the UIUC lab VM: follow Option B of
[`research-portal/REPLICATION.md`](../research-portal/REPLICATION.md) — the CME extractors in
[`research-portal/vm_extractors/`](../research-portal/vm_extractors/), then
`python -m pipeline.merge_vm_data` in [`research-portal/pipeline/`](../research-portal/pipeline/) (or
`python3 -m pipeline.merge_vm_data --cross-only` to refresh only the cross-market comparisons). Tests:

```bash
python3 scripts/check_no_data.py
python -m pytest tests -q
cd research-portal && python -m unittest discover -s tests -v && node tests/portal_smoke.cjs
```
