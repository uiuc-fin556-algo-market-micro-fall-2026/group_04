# AGENTS.md — rules of the road for humans and coding agents

> FIN 556 Group 4 · Session-Level Liquidity Clocks · CME Globex MDP 3.0 data
> Read this before touching anything. It has three parts the course requires — **red lines**, **map**,
> **layers** — plus how an AI agent must behave in this repo. Last updated 2026-12-01 by Jeff (data lane).

## 1. Red lines (non-negotiable, from Prof. Lariviere 11/10 and 11/17)

1. **Never commit market data or donated/vendor software.** No `.pcap`, `.zst`, `.npz`, `.parquet`, `.csv` of
   quotes/trades, no Databento/CME files, no vendor parsers. If it slips in, **do not** delete and force-push
   yourself (history keeps it) — tell the professor and have it purged. `.gitignore` already blocks these; keep it so.
2. **Every number in the report is regenerable from a script in this repo.** No hand-edited tables or figures.
   If a number cannot be traced to a command here, it does not go in the report.
3. **No reverse tunnels, no SSH out of the VM, no direct paths around Guacamole.** Everything on the lab VM goes
   through `vpn2.fintech.illinois.edu/guacamole`; the only outside traffic allowed from the VM is a third-party LLM API.
4. **Disk discipline.** Raw pcaps are read-only on `/db_pcaps`; never copy them. `/home` has a 30 GB quota and is
   currently 100% full — work in `/student_work/<netid>/` (28 TB NFS). Point `HOME` there too (see `scripts/vm_setup.sh`).
5. **One repo is the source of truth.** Feature branches, pull requests to `main`, never overwrite someone else's work.
   Code reaches the VM by `git pull`, never by retyping into the Guacamole terminal.
6. **Honest limits over impressive numbers.** Coverage, gaps and invalid intervals are reported next to every
   metric; a bucket with < 50 % valid book has no metrics, not a guess. The sample is Feb–Apr 2025 and we say so.
7. **Disclose tool use** in the final report: which AI tools were used, for what, what was *not* delegated to them and why.

## 2. Map

### Data (read-only, on the lab VM `fin556btvmcli`)

| Path | What | Size |
|---|---|---|
| `/db_pcaps/glbx_pcaps/YYYYMMDD/dc3-glbx-a-YYYYMMDDTHHMMSS.pcap.zst` | CME Globex MDP 3.0 (SBE schema 1 v13), **Feed A only** (no A/B arbitration), 10-min UTC chunks, 7 channels multiplexed per file | 2025-02-01 → 04-30, 144 files/day, ≈388 GB/day compressed |
| `/db_pcaps/xnas_pcaps/` | NASDAQ ITCH (not used by this project) | ≈24 GB/day |
| `/md/iex_pcaps/` | IEX DEEP 1.0 (not used) | 2017 → |

Channels in the capture = UDP destination port − 14000: **310** E-mini S&P 500 · **312** SOFR / short rates ·
**318** equity futures ex-ES (NQ, YM, RTY, MES, Bitcoin, Nikkei) · **341** CBOT ag options · **344** CBOT Treasury
futures (ZF, ZN, ZB, UB) · **382** NYMEX crude & refined (CL, HO, RB, BZ) · one more to confirm. Not captured: natural
gas (386), COMEX metals (360). Feed A only means ~0.1–2 % of packets are missing; the book layer detects the
resulting `RptSeq` gaps and reports coverage instead of pretending the book is whole.

Instruments we use (SecurityID = `48` on the wire; IDs are **recycled** by CME after expiry, so do not look them up
in the current `secdef.dat` — the authoritative mapping is the per-day secdef that ships with the pcaps, ask the professor):

| Contract | SecurityID | Channel (port) | Tick | Confidence |
|---|---|---|---|---|
| ESH5 (E-mini S&P, Mar-25) | 5002 | 310 → 14310 | 0.25 | price-checked on 2025-02-03 and 02-19 |
| NQ, YM, RTY, MES, Bitcoin | 42003617, 42011026, …, 613425, 42140314 | 318 → 14318 | 0.25 / 1.0 | price-checked |
| ZFH5 (5-Year Note) | 42002219 | 344 → 14344 | 1/128 | price-checked |
| CLH5 (WTI), ZNH5 (10-Year) | **TBD** — find by price fingerprint (CL ≈ 71–76 in Feb-25), confirm with the professor's secdef | 382 → 14382, 344 → 14344 | 0.01, 1/64 | open |

Schema: `ftp://ftp.cmegroup.com/SBEFix/Production/Templates/templates_FixBinary.xml` (v13). The decoder derives its
offsets from that file and carries an embedded copy; `tests/test_pipeline_e2e.py::test_schema_xml_matches_embedded`
asserts the two agree when `CME_TEMPLATES_XML` is set.

### VM access

Cisco Secure Client → `vpn.illinois.edu`, group **"2 Tunnel All"** (the default "Split Tunnel" cannot reach the gateway)
→ `https://vpn2.fintech.illinois.edu/guacamole` → UIUC SSO → `rdp_fin556vm` (Linux Xfce, clock in UTC, hostname
`fin556btvmcli`). If Guacamole says "no access", sign out of **guac** (not the VPN) and back in. If Cisco says
"VPN service not available", the `csc_vpnagent` service is down — start it elevated and set it to Automatic.

Workspace: `/student_work/jiafeng4/` — `venv/` (Python 3.10 + numpy, pandas, pyarrow, zstandard, scipy, lxml, numba),
`repo/` (this repo), `entries/` (extracted arrays), `buckets/` (Parquet + coverage JSON). The system `python3` is
stripped (no pandas, no `xml.etree`) — always use the venv.

### Repo

`github.com/FIN-556-Group4/fin556-team-project` (private; MIT licence for our own code once it is opened after the
professor's data audit — data, vendor software and CME schema files are never part of the repo). On the VM, `scripts/vm_setup.sh` creates a deploy key under
`/student_work/jiafeng4/.ssh` (because `~/.ssh` cannot be written), clones into `/student_work/jiafeng4/repo`, and
installs the venv. Everyone else: `pip install -r requirements.txt numba zstandard` and `python -m pytest tests -q`.

Red line 1 is enforced by machinery, not memory: `.gitignore` blocks data files, `scripts/check_no_data.py` refuses
data-like or > 5 MB files (run by the pre-commit hook and by CI), and CI runs the test-suite on every push and PR.
Enable the hook once per clone: `git config core.hooksPath .githooks`. Key engineering decisions and their reasons are
recorded in `docs/decisions.md`.

## 3. Layers (each one is a command; each one has a check)

| Layer | Code | In → Out | Check before moving on |
|---|---|---|---|
| 0 inventory | `src/pipeline/inventory.py`, `run_all inventory` | one pcap → channels, template counts, schema versions | channels include 310/318/344/382; template 46 dominates, 47 next |
| 1 extract | `src/mdp3/extract.py` (numba), `src/pipeline/extract_file.py`, `run_all extract` | pcap(.zst) → `entries/*.npz` with the target SecurityIDs' book/trade/reset/status/snapshot rows + channel gaps | `*.json` shows `book > 0`, `dropped = 0`, MB/s recorded |
| 2 book | `src/mdp3/book.py` | entries (time-ordered across files) → top-of-book events + coverage | `level_mismatch == 0`; invalid intervals only before the daily reset |
| 3 metrics | `src/mdp3/metrics.py`, `sessions.py`, `src/pipeline/build_buckets.py`, `run_all build` | events + trades → 5-minute UTC buckets: time-weighted spread (ticks/bp), depth L1/L5, imbalance, quote RV, volume; session labels (Tokyo/London/NY local time) | spreads never negative; volume at the US open > lunch; same input → identical Parquet |
| 4 analysis | `src/analysis/liquidity_clock.py` (clock figure, session means), `notebooks/01_liquidity_clocks.py` (starter with TODOs) — Mohak fills in the statistics | buckets → session comparisons, lead/lag of spread vs volatility, liquidity-clock figures, day-to-day stability | notebook runs top-to-bottom in a clean env; every figure saved from a cell |
| 5 report | `docs/report/` (Mohak, to come) | figures + tables → report | every number traceable to layer 3/4 output files; methods note from `docs/decisions.md` |

After layer 3, run `python scripts/sanity_check.py --parquet <bucket files>` (hard checks: nothing negative, `level_mismatch == 0`,
rerun identical with `--compare`; soft: open volume vs lunch, coverage).

Rules that hold across layers: deterministic (no randomness, no wall-clock in outputs); feed a trading day **from its
reset onward** (17:00 Chicago = 22:00/23:00 UTC on the previous calendar date — `run_all build` adds the warm-up files);
only outright levels count as liquidity (implied entries are excluded); MBP10 means depth beyond 10 levels is invisible
and the report says so.

Throughput, measured on a laptop (1.2 KB frames): the numba scanner does 1.37 M pkt/s, 5.2 M pkt/s with the port
filter; decompression (~1.3 TB/day at ≈1.5 GB/s) is the real bottleneck. Full 89 days × 16 workers ≈ 2–3 h; 3 contracts
× 4 weeks ≈ 30 min. Measure on the VM with one real file before scheduling anything.

## 4. How an AI agent must behave here

- **Run `python -m pytest tests -q` before every commit.** No data needed; CI runs it on every push and PR. A change that breaks the tests is not done.
- **Never fabricate or "fix" data.** Pipeline outputs are written by pipeline code; if a number looks wrong, fix the
  code and rerun. Never edit a Parquet/npz/JSON by hand, never paste a result into the report without its command.
- **Surprising claim → second method before telling the team.** "Contract X is not in the data" was wrong twice in one
  night (ES, then CL) because someone read a number off a screenshot. Re-check with `inventory`, a different file, and
  fixed-width output before anyone hears the claim.
- **Stay inside the red lines.** Do not `git add` anything under `data/`, do not create archive/data files in the repo,
  do not store credentials — tokens live in the VM's `/student_work/<netid>/.ssh` or in GitHub, never in files here.
- **Small, explained commits on a feature branch.** The commit message says what changed, why, and how it was checked.
- **Say what you are unsure about.** Mark open items as open (see the table in §2) rather than filling them with guesses.
- **Language.** English is the working language of code, commits, Discord, the report and these docs. `*.zh-CN.md`
  files are mirrors for Chinese readers, not a second source of truth: edit the English file, then the mirror (or say
  in the PR that the mirror lags). Code comments and identifiers are English only.

## 5. Status (2026-12-01, end of day)

Done: VM access verified; data layout and format decoded (MDP 3.0 v13, MBPO 10 levels + MBO); channels identified;
layers 0–3 implemented and tested (merged to `main`, PR #1); sanity-check script; analysis starter (clock figure +
notebook skeleton); CI + data guard; AGENTS.md; bilingual docs; decisions log.
Next, in order: `scripts/vm_setup.sh` on the VM → `run_all inventory` on one file → timed `extract_file` on the
15:00 UTC file → confirm CL and ZN SecurityIDs → one contract × one trading day end-to-end (`coverage.json` clean)
→ full extract for 3 contracts → hand Parquet paths to Mohak for layer 4. Team-lead sit-rep due ~Fri 12/4; final exam
12/8; presentations ~12/17–18.

Reference material for the data engineering (why each decision was made, pitfalls of the night): Jeff keeps a private
handbook; the commands are all in `docs/pipeline.md`.
