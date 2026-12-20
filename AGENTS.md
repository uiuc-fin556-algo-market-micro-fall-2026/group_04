# AGENTS.md — rules of the road for humans and coding agents

> FIN 556 Group 4 · Session-Level Liquidity Clocks · CME Globex MDP 3.0 data
> Read this before touching anything. It has three parts the course requires — **red lines**, **map**,
> **layers** — plus how an AI agent must behave in this repo. Last updated 2026-12-19 by Jeff (data lane).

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
   **2026-12-05:** `/student_work` was no longer mounted after that day's reboot (it is not in `/etc/fstab`; ask the
   professor to remount it). Until it is back the pipeline runs from the RAM disk `/dev/shm/<netid>/` (on 12-05/06: `/dev/shm/jf`; 63 GB, lost on
   reboot; `scripts/run_day_by_day.sh` keeps one date at a time and resumes). That day `/home` had 15 GB free and no
   quota. Keep large outputs off both. **The VM is shared — other students' jobs run on it.** Read `MemAvailable`
   before starting a batch and stay well inside it: `scripts/build_period.sh` caps its own jobs ((available − 10 GB) /
   6 GB). On 2026-12-06 sixteen parallel builds of the old replay exhausted the 125 GB, the desktop session went
   black and the builds of several dates were killed.
5. **One repo is the source of truth.** Feature branches, pull requests to `main`, never overwrite someone else's work.
   Code reaches the VM by `git pull`, never by retyping into the Guacamole terminal. The VM authenticates with a
   deploy key (`/home/<netid>/.ssh/id_ed25519`, registered under the repo's *Settings → Deploy keys*; the org policy
   had deploy keys disabled until the owner enabled them on 2026-12-05). Never put a personal token or a personal
   SSH key on the VM. Results come back through Guacamole's own file transfer (menu → 设备/Devices), not through
   tunnels.
6. **Honest limits over impressive numbers.** Coverage, gaps and invalid intervals are reported next to every
   metric; a bucket with < 50 % valid book has no metrics, not a guess. The sample is Feb–Apr 2025 and we say so.
7. **Disclose tool use** in the final report: which AI tools were used, for what, what was *not* delegated to them and why.

## 2. Map

### Data (read-only, on the lab VM `fin556btvmcli`)

| Path | What | Size |
|---|---|---|
| `/db_pcaps/glbx_pcaps/YYYYMMDD/dc3-glbx-a-YYYYMMDDTHHMMSS.pcap.zst` | CME Globex MDP 3.0 (SBE schema 1 v13), **Feed A only** (no A/B arbitration), 10-min UTC chunks, the full Globex feed multiplexed per file: 55 channels in the 2025-02-03 15:00 file (10.56 GB compressed, 50.4 M packets) | 2025-02-01 → 04-30, 144 files/day, ≈388 GB/day compressed |
| `/db_pcaps/xnas_pcaps/` | NASDAQ ITCH (not used by this project) | ≈24 GB/day |
| `/md/iex_pcaps/` | IEX DEEP 1.0 (not used) | 2017 → |

Channels in the capture = UDP destination port − 14000. Measured with `run_all inventory` on the 2025-02-03 15:00 UTC
file (10.56 GB compressed, 50,450,837 packets, commit 3a51b88): **55 channels — the full Globex feed, futures and
options of every complex.** Futures channels we use: **310** E-mini S&P 500 (ES, MES; 491,689 packets) · **318**
equity futures ex-ES (NQ, YM, RTY, MES, Bitcoin, Nikkei; 3.15 M) · **344** CBOT Treasury futures (ZF, ZN, ZB, UB;
0.85 M) · **382** NYMEX crude & refined (CL, HO, RB, BZ; 2.66 M) · **386** natural gas & other non-crude energy (NG;
0.27 M) · **360** COMEX (GC, SI, HG; 0.31 M) · **314** FX futures (6E, 6J, …; 0.66 M) · 312 CME rate futures ·
340 / 316 CBOT / CME commodity futures · 326 crypto futures · 342 CBOT equity index futures · 430 / 440 BMD / GME.
Options have their own channels (311, ES options alone, is 16.8 % of the file; then 345, 319, 361, 341, 383). Thirteen
ids are not in the Dec-01 `config.xml` snapshot (346 with 9.5 % of the packets, 210, 212, 211, 460, 261, 251, 230–234,
200 / 201, 315, 320): identify them before using them. The only non-MDP traffic is 97 packets on UDP ports 67 and
10004. The Dec-1 statement that seven channels were captured and natural gas / COMEX were missing was wrong (a
handful of packets read off a screenshot); the table is regenerated by `run_all inventory`. Feed A only: on the four
days checked (2025-02-03 / 04 / 28 and 04-02) the channel-sequence tracking of the extractor found **no lost packet
on the ES channel (310)** — and on 02-04 on none of the 55 channels — so the loss rule has not yet been exercised by
real data. Loss is detected on the channel's packet sequence numbers (`gap` rows), not on `RptSeq`: that number
counts every message type of the instrument and jumps between 11 % of ESH5's consecutive book updates when nothing
was lost (docs/decisions.md D16). Ethernet / IPv4 / UDP headers are
big-endian on the wire; only the SBE payload is little-endian (`tests/test_network_byte_order.py`).

Instruments we use (SecurityID = `48` on the wire; IDs are **recycled** by CME after expiry, so do not look them up
in the current `secdef.dat` — the authoritative mapping is the per-day secdef that ships with the pcaps, ask the professor):

| Contract | SecurityID | Channel (port) | Tick | Confidence |
|---|---|---|---|---|
| ESH5 (E-mini S&P, Mar-25) | 5002 | 310 → 14310 | 0.25 | price-checked on 2025-02-03 and 02-19 |
| ESM5 (E-mini S&P, Jun-25) | 4916 | 310 → 14310 | 0.25 | confirmed by behaviour: about 55 points above 5002 on 02-03, and the only liquid one after ESH5 expired (16.2 M book messages on 04-02, none for 5002); not checked against a secdef. **The ES series must be rolled from ESH5 to ESM5 in March (D19).** |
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

**Course repository (2026-12-19):** the final submission goes to `github.com/uiuc-fin556-algo-market-micro-fall-2026/group_04`,
which mirrors this repository - its `main` is pushed from `main` here. Only its maintainers (Jeff, Mohak) can push there:
keep working here and ask one of them to mirror. The pipeline on `main` is the validated one of
`fix/liquidity-clock-x-units`; the pipeline changes of `918589e` are not ported yet (D23).

## 3. Layers (each one is a command; each one has a check)

| Layer | Code | In → Out | Check before moving on |
|---|---|---|---|
| 0 inventory | `src/pipeline/inventory.py`, `run_all inventory` | one pcap → channels, template counts, schema versions | 55 channels incl. 310/318/344/382/386/360/314; `other_ports` = {67, 10004}; channels + other_ports sum to `packets`; template 46 ≈ 84 %, 47 ≈ 15 % |
| 1 extract | `src/mdp3/extract.py` (numba), `src/pipeline/extract_file.py`, `run_all extract` | pcap(.zst) → `entries/*.npz` with the target SecurityIDs' book/trade/reset/status/snapshot rows + channel gaps | `*.json` shows `book > 0`, `dropped = 0`, MB/s recorded |
| 2 book | `src/mdp3/book.py` | entries (in capture order across files) → top-of-book events + coverage | `level_mismatch == 0`. With the default `learn` bootstrap (D15, adopted 12-06) after the first 25–400 messages every level check agrees — 0 and 12 disagreements on ESH5 02-04 and 02-28 (`scripts/bootstrap_sensitivity.py`). With `--bootstrap reset` (captures that carry reset markers) invalid intervals only before the daily reset |
| 3 metrics | `src/mdp3/metrics.py`, `sessions.py`, `src/pipeline/build_buckets.py`, `run_all build` | events + trades → 5-minute UTC buckets: time-weighted spread (ticks/bp), depth L1/L5, imbalance, quote RV, volume; session labels (Tokyo/London/NY local time) | spreads never negative; volume at the US open > lunch; same input → identical Parquet |
| 4 analysis | `src/analysis/liquidity_clock.py` (clock figure, session means), `notebooks/01_liquidity_clocks.py` (starter with TODOs) — Mohak fills in the statistics | buckets → session comparisons, lead/lag of spread vs volatility, liquidity-clock figures, day-to-day stability | notebook runs top-to-bottom in a clean env; every figure saved from a cell |
| 5 report | `docs/report/` (figures in `docs/report/figs/`; results note `docs/results_liquidity_clocks.md`) | figures + tables → report | every number traceable to layer 3/4 output files; methods note from `docs/decisions.md` |

After layer 3, run `python scripts/sanity_check.py --parquet <bucket files>` (hard checks: nothing negative, `level_mismatch == 0`,
rerun identical with `--compare`; soft: open volume vs lunch, coverage).

Rules that hold across layers: deterministic (no randomness, no wall-clock in outputs); feed a trading day **from its
reset onward** (17:00 Chicago = 22:00/23:00 UTC on the previous calendar date — `run_all build` adds the warm-up files);
only outright levels count as liquidity (implied entries are excluded); MBP10 means depth beyond 10 levels is invisible
and the report says so — and the book itself keeps only the ten published levels, because the feed stops maintaining a
level once it has fallen out of them (D17).

Throughput, measured on the VM on 2026-12-05 (192 cores, pcaps over NFS): one ES-only extract of the 10.56 GB
2025-02-03 15:00 UTC file takes 98.5 s at 107 MB/s compressed, CPU-bound in one thread (user 94.5 s). Eleven such
files in parallel run at 83–93 MB/s each, about 1 GB/s in aggregate. The archive is 23.6 TB (≈61 core-hours of
decoding), so the full period takes roughly 3.5–6.5 h with 24 workers, depending on where NFS stops scaling. Use
`scripts/run_day_by_day.sh` for it. The laptop numbers (scanner 1.37 M / 5.2 M pkt/s) are not the bottleneck.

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

## 5. Status

### Final submission (2026-12-19)

- The final submission is the course repository `github.com/uiuc-fin556-algo-market-micro-fall-2026/group_04` (see "Course repository" in §2); its `main` mirrors `main` of the development repository.
- The research portal (`research-portal/`, five tabs, six themes including Claude, an ⓘ tooltip on Tabs 02 and 03 explaining the missing CME dates) and Yicheng Yang's contract-size ladder study (`research/ladders/`, shown on portal tab 01) are on `main`.
- Professor-feedback updates are in the portal (`918589e`: CME Group naming, UIUC `/db_pcaps/` attribution, 08:30–15:00 CT US hours, China–US gaps, copper ex-VAT basis, lead-lag fix, BTCG5 distribution). The pipeline changes of `918589e` are deferred (D23).
- Session tables and the Bitcoin liquidity clocks: `docs/results_liquidity_clocks.md`.

### History: 2026-12-06

Done on 12-06: the full-period ES extract finished (12,139 files, 0 failed, 241 min). On real data the replay was
rebuilt: loss is read from the channel's packet sequence (D16), the book is a ten-level window (D17), messages are
replayed in capture order and the batch deletes follow FIX (D18); every change has a regression test that fails
with the old code (one of them exposed the synthetic encoder, which had hidden multi-message packets from every
test). The candidate learn bootstrap was measured on four days (D15): after
the first messages the reconstructed book agrees with every level check the feed offers, coverage 1.000 in every
session, trust never lost. On 12-06 the data lane adopted it as the default (`--bootstrap learn`, K = 100; `reset`
stays available for captures that carry reset markers).

**Open, in order:**
1. *Roll (D19):* ESH5 expired on 2025-03-21. By volume (`scripts/roll_date.py`) ESM5 overtakes ESH5 on 2025-03-17
   (53 % of the volume that day, 74 % the next); `scripts/front_month.py --roll 20250317` builds the front-month
   series on that date. For the team to confirm.
2. *Rebuild every bucket file of 2026-12-06.* Their `spread_ticks`, `last_px`, `high_px` and `low_px` are a hundred
   times too large (D20: the feed's price mantissa is 1e-9 of the display unit, 0.01 points for ES; the pipeline
   assumed 1e-9 of a point). The scale is now read from the data. ESM5 for 03-23..04-30 was never built in that run
   (`build()` raised SystemExit, fixed in 44c76b3). 2–14 % of trades print outside the quote that prevailed just
   before them; their distance is to be recomputed with the right scale (the earlier "all more than 20 ticks" is
   withdrawn). The extractor does not keep the trade condition; add it before any trade-price metric.
3. ESH5 on the Sundays 03-09 and 03-16: 364,007 book messages but 3 level checks and 0 events - not understood yet.
3. Identify the 13 channel ids missing from the config snapshot; confirm CL and ZN. MBO (template 47) is on every
   futures channel checked (310, 311, 314, 318, 344, 360, 382, 386) but the extractor does not decode it yet.
4. Ask the professor to remount `/student_work` (RAM-disk results are lost on reboot).

### History: 2026-12-05

Done on 12-05: `/student_work` was gone after the day's reboot, so venv and repo were rebuilt on the RAM disk
`/dev/shm/jf`; the org policy "Deploy keys" was enabled by the owner and a read/write deploy key registered;
three real-data bugs were fixed with regression tests (UDP port and length read little-endian, and the synthetic
encoder had the same mistake; `inventory_file` dropped non-MDP ports; `sanity_check` passed a file with zero trusted
book); the capture was measured as the full 55-channel feed; ES extraction was timed on the VM;
`scripts/run_day_by_day.sh` was added.
**Running:** the full-period ES extract (2025-02-02 → 04-30, SecurityIDs 5002 and 4916, channel 310) started at
03:39 UTC on the VM with 20 workers, about 8 h; log `/dev/shm/jf/log/extract_full.log`, entries `/dev/shm/jf/entries`.

**Open, in order:**
1. *The book never becomes trusted on real data.* The trust rules (first full re-send after a ChannelReset4, a `J`
   entry, a snapshot) are never met: this capture carries none of the three, and at the start of the week the book
   already holds resting GTC orders. A day built with the Dec-1 rules has `events = 0` and coverage 0. A new
   bootstrap rule is a design decision for the whole team. Proposal: start from an empty book at the first captured
   update, call the book trusted once the feed's `MDPriceLevel` agrees with the reconstructed rank for N consecutive
   updates on both sides, invalidate on a RptSeq gap or a crossed book, and report how long that warm-up takes.
   Until it is decided and validated, **no Parquet from this repo is usable**.
2. Confirm the SecurityIDs by price: ESH5 = 5002 (price-checked); ESM5 = 4916 (about 55 points above ESH5 on
   02-03, far fewer updates; not confirmed against a secdef). 42005347 is not on channel 310.
3. Identify the 13 channel ids missing from the config snapshot; confirm CL and ZN.
4. Ask the professor to remount `/student_work` (RAM-disk results are lost on reboot).

### History: 2026-12-01, end of day

Done: VM access verified; data layout and format decoded (MDP 3.0 v13, MBPO 10 levels + MBO); channels identified;
layers 0–3 implemented and tested (merged to `main`, PR #1); sanity-check script; analysis starter (clock figure +
notebook skeleton); CI + data guard; AGENTS.md; bilingual docs; decisions log.
Next, in order: `scripts/vm_setup.sh` on the VM → `run_all inventory` on one file → timed `extract_file` on the
15:00 UTC file → confirm CL and ZN SecurityIDs → one contract × one trading day end-to-end (`coverage.json` clean)
→ full extract for 3 contracts → hand Parquet paths to Mohak for layer 4. Team-lead sit-rep due ~Fri 12/4; final exam
12/8; presentations ~12/17–18.

Reference material for the data engineering (why each decision was made, pitfalls of the night): Jeff keeps a private
handbook; the commands are all in `docs/pipeline.md`.
