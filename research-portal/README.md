# FIN 556 · Commodity Research Portal

> **Replicating this portal?** Start with [REPLICATION.md](REPLICATION.md): Option A serves the included, pre-merged data in one command; Option B regenerates the CME futures/options JSON from `/db_pcaps/` on the UIUC VM with [`vm_extractors/`](vm_extractors/), merges it, and runs the tests. It also lists the hard data rules and the verified coverage and caveats.

Winston’s final presentation covers six China–CME pairs from February through April 2025. LIVE means local data is loaded for this historical window. China observations come from Tushare and cached FX fixes. The UIUC VM is the sole CME source. No external CME vendor, API key or market-data SDK is used.

## Launch

Run `./run_portal.sh` and open http://127.0.0.1:8556. Override the port with `PORT=9000 ./run_portal.sh`. The server binds to loopback. The browser loads Plotly 2.35.2 from its CDN. Market data stays local.

## Refresh China data

From the project root, activate the existing environment. A refresh needs a configured `TUSHARE_TOKEN`. Skip the fetch to reuse local parquet caches.

```bash
source <your-venv>/bin/activate
python -m pipeline.fetch_china --refresh
python -m pipeline.build_portal_data
```

The fetcher writes five caches to `data/raw/`. Analytics aligns options with their own futures contract, uses paired closes for traded strikes with positive closes, and otherwise uses paired settlements. Four valid active OTM strikes trigger active-only interpolation. Missing wings remain blank outside the strike range. The builder writes strict JSON into `portal/data/`. The ES module reads the manifest and the futures and options reports directly.

## Add VM coverage

Place any available `cme_ladder.json`, `cme_futures.json` and `cme_options.json` in `data/vm_dropin/` following [the handoff schema](VM_DATA_SCHEMAS.md). Run `python -m pipeline.merge_vm_data` and reload. Futures and options comparisons appear under each commodity’s `cross_market` field. Ladder statistics use a separate file. AWAITING VM DATA — SCHEMA PREVIEW identifies illustrative ladder values. Never submit example files as market data.

## Verify

Run `python -m unittest discover -s tests -v` and `node tests/portal_smoke.cjs`. The latter checks rendering logic and chart inputs with a stubbed browser and plotting API.
