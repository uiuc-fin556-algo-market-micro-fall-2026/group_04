# Pass 2 · 2026-12-18

- Rebuilt China futures and options from the local parquet caches. Each of the six pairs has 60 sessions ending 2025-04-30. All six JSON files passed strict parsing.
- Checked AU2506 against the raw 780.30 futures close. Interpolation at K/F of 0.90, 1.00 and 1.10 gives 36.17%, 29.57% and 35.32%. The ATM bracket is the 776 put at 29.12% and the 784 call at 29.95%.
- All 12 Python tests passed. The portal build, JavaScript syntax check, Node view and trace smoke test, launcher syntax and executable check passed.
- At this pass VM coverage was empty and the three-tier ladder showed a schema preview. Superseded: the live ladder data is now committed (`portal/data/cme_ladder.json`, five commodities on 2025-02-04).
- The sandbox blocked loopback server binding and Chrome startup. Approval requests failed. Actual browser rendering, CDN loading, printing and browser console output remain unverified.
- Scoped the 18px UI icon rule in `portal/styles.css` to exclude all SVGs inside `.plot` and `.js-plotly-plot`, preserving Plotly chart dimensions, fills and strokes.
- Fixed Plotly axis sharing in `portal/app.js`. Each axis and split domain now gets a fresh object so inferred category types cannot leak across axes or tabs. `node --check portal/app.js`, `node tests/portal_smoke.cjs`, and a direct mutation isolation check passed.
