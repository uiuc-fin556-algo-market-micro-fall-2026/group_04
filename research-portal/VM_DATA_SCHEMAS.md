# FIN 556 VM data handoff

All CME data comes strictly from the UIUC VM `/db_pcaps/` dataset. Keep the files local. The examples below use invented values to illustrate the format.

From the project root, use the project Python environment. Populate the five China parquet caches once with `python -m pipeline.fetch_china` using credentials already configured in the environment. Add `--refresh` to replace caches. Place any combination of the three UTF-8 JSON files below in `data/vm_dropin/`. Rebuild after each change with one command.

```bash
python -m pipeline.merge_vm_data
```

The command reads local files only. It writes `portal/data/manifest.json`, `futures.json`, `options.json` and three `*.schema_example.json` previews. A live `cme_ladder.json` is published only while its input exists. Files marked `"is_example_preview": true` are rejected as inputs. Remove a drop-in and rebuild to remove its contribution.

## Shared conventions

The root object contains a `commodities` object. Each key below maps to an array of records. Include only available commodities. Futures and options require one record per commodity per trading date, with ISO date strings YYYY-MM-DD. Use exchange trading dates, including for overnight sessions. January 2025 provides optional rolling history. Reports cover February 1 through April 30 inclusive. Supply finite JSON numbers, decimal volatility (0.20 means 20%), and nonnegative integer contract counts. Use null for unavailable IV or RV. Omit missing sessions.

| Key | China | CME | China quote | Required CME price unit |
|---|---|---|---|---|
| gold | AU.SHF | GC | RMB/g | USD/troy oz |
| silver | AG.SHF | SI | RMB/kg | USD/troy oz |
| copper | CU.SHF | HG | RMB/mt | USD/lb |
| crude | SC.INE | CL | RMB/bbl | USD/bbl |
| soybeans | A.DCE | ZS | RMB/mt | USD/bu |
| soymeal | M.DCE | ZM | RMB/mt | USD/short ton |

Convert cents to dollars before export. Chinese copper includes 13% VAT. The separate ex-VAT series divides the China USD price by 1.13 before subtracting CME. SC uses bonded warehouses and is VAT-exempt. Domestic non-GMO DCE a and CBOT GMO ZS have different deliverable specifications.

## `data/vm_dropin/cme_ladder.json`

Each snapshot has a delivery symbol string, a UTC ISO 8601 timestamp string ending in Z, and bids and asks as arrays of [price number, quantity integer] levels. Sort best first, descending bids and ascending asks. Quantities are resting contracts per level. Multiple timestamps are allowed.

```json
{
  "commodities": {
    "gold": [
      {
        "symbol": "GCJ5",
        "timestamp": "2025-02-03T15:00:00Z",
        "bids": [
          [
            2800.0,
            4
          ]
        ],
        "asks": [
          [
            2800.1,
            6
          ]
        ]
      }
    ]
  }
}
```

## `data/vm_dropin/cme_futures.json`

Use the selected liquid delivery contract for each session. Provide trade_date, contract (symbol string), settle_usd (positive number in the table unit), vol (daily contracts traded) and oi (end-of-day open contracts).

```json
{
  "commodities": {
    "gold": [
      {
        "trade_date": "2025-02-03",
        "contract": "GCJ5",
        "settle_usd": 2800.0,
        "vol": 50000,
        "oi": 90000
      }
    ]
  }
}
```

## `data/vm_dropin/cme_options.json`

Provide trade_date, atm_iv and rv_20d (annualized numbers), total_vol and total_oi (all expiry counts), skew_buckets (object with the five string keys shown and IV numbers or null), and term_structure (array). Each term contains expiry (string label), maturity_date (ISO date), dte (integer calendar days), atm_iv, vol and oi for that expiry. Use an empty array if there are no terms. Use the underlying futures settlement for K/F and for realized volatility.

```json
{
  "commodities": {
    "gold": [
      {
        "trade_date": "2025-02-03",
        "atm_iv": 0.2,
        "rv_20d": 0.18,
        "total_vol": 8000,
        "total_oi": 12000,
        "skew_buckets": {
          "0.90": 0.24,
          "0.95": 0.22,
          "1.00": 0.2,
          "1.05": 0.19,
          "1.10": 0.21
        },
        "term_structure": [
          {
            "expiry": "GCJ5",
            "maturity_date": "2025-03-26",
            "dte": 51,
            "atm_iv": 0.2,
            "vol": 8000,
            "oi": 12000
          }
        ]
      }
    ]
  }
}
```

## Reading the reports

Each commodity has series and summary fields. The optional cross_market object contains matched dates, with CME fields prefixed by cme_. The manifest lists supplied commodity groups and FX sources. FX uses the last available USD/CNY observation on or before each date. Offshore CNH is a labeled fallback. Returns use local settlements and include contract switches. RV uses 20 sample log returns annualized by √252. Rolling statistics require a full window.

Basis equals China USD minus CME USD. Basis percent divides by CME USD and multiplies by 100. Z-scores use the current and previous 19 matched observations with sample standard deviation. Regime counts include ±2 boundaries. Volume and OI ratios divide China counts by CME counts. Contract sizes differ. Lead–lag regressions include an intercept and use returns between common dates. Prior US returns predict China returns, and China returns predict same-date US returns. Scatter pairs are [predictor, response]. Hit rate is the fraction of matching signs. Timing and rolls can affect these descriptive estimates.

For comparable options, use expiries at least seven calendar days out. Rank expiries with four or more valid OTM strikes by volume then OI. Interpolate OTM IV linearly in K/F without extrapolation. Daily activity counts distinct listed option series by expiry, side and strike, including expiries outside the smile filter. Active means positive volume. Active percentage runs from 0 to 100. IV difference is CME minus China. Each venue’s IV–RV spread subtracts its own trailing RV. Missing or nonfinite outputs become null.

## Presentation fields

The `*.schema_example.json` files are illustration previews only (`is_example_preview`: true); the live ladder data is in `portal/data/cme_ladder.json`. See [the three-tier example](portal/data/cme_ladder.schema_example.json). For the ladder analysis, include one summary snapshot per tier with the following additional fields. Other snapshots may omit these fields.

- `tier` identifies Full, Mini or Micro. Supply `alpha` and `t_stat` for the VECM adjustment coefficient and its t-statistic.
- `IS`, `CS` and `ILS` are decimal information, component and information leadership shares across tiers.
- `session_volume` maps session names to traded contract counts. Use the same session definitions across tiers. Supply `midquote_bias` in the commodity's CME quote unit.

Futures can additionally provide positive `open_usd` and `close_usd` prices for each date. With both fields, regress each opening gap (log open relative to previous close) on the other venue’s close-to-close log return. Use the prior matched US date for China and same matched China date for the US. Check session timing before drawing causal conclusions. Settlement-only exports retain the proxy regressions described above.
