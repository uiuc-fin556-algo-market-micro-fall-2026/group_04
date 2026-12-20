# FIN 556 Group 4 — Research Portal Guide (Team Overview)

Everything is now live on `main` in the final course repository `uiuc-fin556-algo-market-micro-fall-2026/group_04` under `research-portal/` (mirrored from `FIN-556-Group4/fin556-team-project`).

---

## 1. How to Open the Portal (10 Seconds)

No installs or build steps needed — just pull `main` and start a local web server:

```bash
git checkout main && git pull
bash research-portal/run_portal.sh
```

Then open **http://127.0.0.1:8556** in your browser.
*(Don't double-click `index.html` directly — the browser needs a local server to load the JSON data files.)*

- Press **`F1`–`F5`** (or click the top bar) to switch tabs.
- Use the **top-right theme switcher** to toggle between 6 visual styles (`Desk`, `Editorial`, `Swiss`, `Koyfin`, `Memo`, `Claude`).

---

## 2. How the Pipeline Works (End to End)

Raw CME market data is huge and licensed, so **all heavy processing happens on the UIUC VM (`fin556btvmcli`)** and **only small aggregated JSON files (< 5 MB)** live in GitHub:

```text
  [1. Raw Data on UIUC VM]
      ├── /db_pcaps/                         (CME Globex MDP 3.0 captures, Feb–Apr 2025)
      ├── /student_work/ziw5/china_raw/      (China Tushare futures, options & USDCNY FX)
      └── /student_work/jiafeng4/buckets/    (Jeff's 5-min MDP 3.0 order-book buckets)
                    │
                    ▼
  [2. VM Extractors & Merge Pipeline]
      ├── research-portal/vm_extractors/     (C/Python CME decoders + liquidity-clock aggregator)
      └── research-portal/pipeline/          (Aligns CME & China dates, FX, contract units)
                    │
                    ▼  (only tiny summary JSONs leave the VM)
  [3. Committed Portal Data]  (research-portal/portal/data/)
      ├── cme_ladder.json         (5 KB)
      ├── futures.json            (630 KB)
      ├── options.json            (3.37 MB)
      └── liquidity_clocks.json   (434 KB)
                    │
                    ▼
  [4. Static Interactive Portal]  (research-portal/portal/)
      └── index.html + app.js + styles.css   (Plotly charts, 5 tabs, 6 themes)
```

---

## 3. What Each Portal Tab Includes

### `F1` · Executive Signal Matrix
- **What it is:** The landing overview that ties all four research modules together on one screen.
- **What's inside:** Headline findings and quick-jump cards into each module so presenters can frame the whole story before drilling into charts.

### `F2` · CME Contract-Size Ladder
- **Yicheng Yang’s 60-day study** (`yicheng_study.json`) opens with 21 pairs across 13 underlyings and a definitions card. Switch price measures and sessions to compare information shares, see the **Who leads** scatter (the small contract's information share against its trading share, by tick size), then explore tick bias, trade pass-through, the Bitcoin expiry shift with daily distributions, and a full 21-ladder table (contract names, IS with bounds, CS, ILS). The file is written by `research/ladders/paper/build/make_portal.py` from the study's committed results; code and paper are in [`research/ladders/`](../research/ladders/).
- **Team VECM drill-down** (`cme_ladder.json`) follows the study. Select a commodity to compare price discovery, session liquidity and midquote bias.
- **Coverage** for the partial 2025-02-04 session includes Full/Micro gold, silver, copper and crude, plus Full/Mini soybeans (XK). The Feb 2 definitions showed no smaller soymeal (ZM) contract. See [VM rerun instructions](REPLICATION.md#module-01--cme-contract-size-ladder) for `vm_extractors/extract_cme_ladder.py`.

### `F3` · Cross-Market Futures (`futures.json`)
- **What it is:** Side-by-side comparison of **CME Group vs. China domestic futures** across 6 commodities (57 CME trading days from Feb 3 – Apr 29, 2025; 54 dates aligned with China).
- **What's inside:** FX-adjusted price/basis comparisons, cross-market spreads, return co-movement, and volume/open-interest dynamics built from `/db_pcaps/` + China Tushare futures caches. An **ⓘ** button next to the "Settlement price overlay" chart title explains the missing CME dates on hover or keyboard focus (Esc closes it).

### `F4` · Cross-Market Options & Volatility (`options.json`)
- **What it is:** Implied volatility and options-surface comparison between US (CME) and China commodity options.
- **What's inside:** Interactive IV smiles/surfaces, term structure, skew, and cross-market volatility differentials aligned across the Feb–Apr 2025 window. An **ⓘ** button next to the "ATM implied and realized volatility" chart title explains the missing CME dates on hover or keyboard focus (Esc closes it).

### `F5` · Intraday Liquidity Clocks (`liquidity_clocks.json`)
- **What it is:** 24-hour Chicago-time (`America/Chicago`) intraday microstructure comparison of **ES front-month (Feb 3 – Apr 30, 2025)** vs. **CME Bitcoin Feb front-month (`BTCG5`, `S42078358`, Feb 3 – Feb 28, 2025)** built directly from Jeff's MDP 3.0 5-minute order-book buckets.
- **What's inside:**
  - **Headline KPI strip:** Trading days, US vs. Asia 5-level bid depth (`ES` rises `2.13×` from ~103 to ~219 contracts; `BTC` stays flat near ~12–13), US spreads (`0.476 bp` ES vs. `4.930 bp` BTC), and Europe+US volatility peak (`19.43 bp` ES vs. `27.44 bp` BTC).
  - **Main 24-Hour Clock:** Switch across all 8 metrics (spread in bp/ticks, top-of-book & 5-level bid/ask depth, 5-level imbalance, 5-min realized vol, 5-min volume, coverage), 4 comparison modes (`ES vs BTC` dual-axis, `ES` with IQR band, `ESH5 vs ESM5` March roll, `BTC` with IQR band), Mean/Median, and linear/log scale. The 16:00–17:00 CT Globex maintenance halt is cleanly masked so overnight curves stay readable.
  - **4-Panel Overview:** Spread, 5-Level Bid Depth, Realized Vol, and Volume side by side for quick slide viewing.
  - **Session Means & Daily Stability:** Asia / Europe / US indexed comparison (using Jeff's D21 trusted-book rule and full US cash session, 08:30–15:00 CT) next to day-by-day depth stability marking the March 17 ES roll.

---

## 4. Where Shared Files Live on the UIUC VM

Both folders below use `711` permissions on the top folder (so `ls /student_work/<user>` is blocked, just go straight to the subfolder path):

- **Winston's shared data:**
  - `/student_work/ziw5/china_raw/` — China Tushare futures, options & FX Parquets
  - `/student_work/ziw5/cme_futopt/out/` — Extracted CME futures & options JSONs
  - `/student_work/ziw5/fin556-portal/portal/data/` — Merged portal JSONs
  - `/student_work/ziw5/liqclock/` — Liquidity-clock extractor & output JSON
- **Jeff's shared data:**
  - `/student_work/jiafeng4/buckets/` — ES & BTC 5-minute Parquets and D21 session CSVs

---

## 5. Three Quick Ground Rules Before Pushing Changes

1. **Never commit raw data or Parquets** — only code, docs, and small aggregated JSONs under 5 MB.
2. **Run the two checks** from the repo root before pushing:
   ```bash
   python3 scripts/check_no_data.py
   node research-portal/tests/portal_smoke.cjs
   ```
3. **Full step-by-step rebuild instructions** live in `research-portal/REPLICATION.md`.

---

## Reference Docs
- [REPLICATION.md](REPLICATION.md) — full step-by-step instructions to serve Option A or rebuild all CME, China, and Liquidity Clocks JSONs from the UIUC VM (Option B).
- [VM_DATA_SCHEMAS.md](VM_DATA_SCHEMAS.md) — handoff schemas for `cme_ladder.json`, `cme_futures.json`, and `cme_options.json`.
