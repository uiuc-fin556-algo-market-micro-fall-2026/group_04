# Liquidity Clocks — CME Globex futures, from raw exchange pcap to the report

**English** | [简体中文](README.zh-CN.md)

> FIN 556 (Algorithmic Market Microstructure, Prof. David Lariviere) · Group 4
> **How does liquidity move around the clock?** We measure bid-ask spread, depth at the best prices, order-book
> imbalance and realised volatility of CME Globex futures across the Asian, European and US sessions — starting from
> the exchange's raw multicast captures, with every number in the report regenerable from this repo.

[![pipeline: MDP 3.0 pcap → order book → 5-minute buckets](https://img.shields.io/badge/pipeline-pcap%20%E2%86%92%20book%20%E2%86%92%20buckets-blue)](docs/pipeline.md)
[![tests](https://img.shields.io/badge/tests-61%20passing%2C%20no%20data%20needed-brightgreen)](tests/)
[![CI](https://github.com/uiuc-fin556-algo-market-micro-fall-2026/group_04/actions/workflows/ci.yml/badge.svg)](https://github.com/uiuc-fin556-algo-market-micro-fall-2026/group_04/actions/workflows/ci.yml)
[![decoder](https://img.shields.io/badge/decoder-1.4%E2%80%935.2%20M%20pkt%2Fs%20(numba)-orange)](src/mdp3/extract.py)
[![language](https://img.shields.io/badge/docs-EN%20%2B%20%E4%B8%AD%E6%96%87-informational)](README.zh-CN.md)

## What makes it hard — and what we built

| The problem | Our answer | Where |
|---|---|---|
| **Raw CME MDP 3.0 captures**: zstd-compressed pcap, ≈388 GB/day, SBE-encoded, 7 channels multiplexed in every 10-minute file, Feed A only | A **numba decoder** that frames, filters and extracts in one pass — 1.4 M packets/s, 5.2 M with a channel filter — and keeps only the instruments we study | [`src/mdp3/extract.py`](src/mdp3/extract.py), [`schema.py`](src/mdp3/schema.py) |
| **You cannot trust a book built from increments**: packets go missing (no Feed B), levels shift after every delete, resets happen nightly | A **book replayer with the exchange's rules** (level shifts, implied vs outright, ChannelReset / BookReset / snapshot recovery, per-instrument `RptSeq` tracking) that **reports coverage** instead of pretending the book is whole | [`src/mdp3/book.py`](src/mdp3/book.py) |
| **"Sessions" are not fixed UTC hours**: the sample spans two DST switches | Session labels in Tokyo / London / New York **local cash-market time**, plus the Globex maintenance halt | [`src/mdp3/sessions.py`](src/mdp3/sessions.py) |
| **The professor's bar**: reliable, repeatable, version-controlled data processing; every number traceable | One command per layer, deterministic outputs, a test-suite that needs no data (run by CI on every push), and an [`AGENTS.md`](AGENTS.md) that humans and coding agents both follow | [`src/pipeline/`](src/pipeline/), [`tests/`](tests/), [`AGENTS.md`](AGENTS.md) |

```mermaid
flowchart LR
    A["/db_pcaps/glbx_pcaps/*.pcap.zst<br/>Feed A · 7 channels · 388 GB/day"] -->|inventory| B["channels & templates<br/>in a file"]
    A -->|extract · numba| C["entries/*.npz<br/>only the contracts we study"]
    C -->|book replay · coverage-aware| D["top-of-book events<br/>+ invalid intervals"]
    D -->|5-min buckets| E["buckets/*.parquet<br/>spread · depth · imbalance · RV · volume · session"]
    E --> F["analysis & figures<br/>(liquidity clocks)"] --> G["report & slides"]
```

<details>
<summary><b>Under the hood</b>: what one CME MDP 3.0 packet looks like (schema id 1, v13) — click to expand</summary>

```
pcap record ──▶ Ethernet(14) ──▶ IPv4 ──▶ UDP(8) ──▶ MDP 3.0 packet
                                                  ┌─ Packet header 12 B: MsgSeqNum u32 | SendingTime u64 (ns)
                                                  ├─ message 1: MsgSize u16 · SBE header 8 B (blockLength, templateId, schemaId, version) · body
                                                  │    template 46  MDIncrementalRefreshBook46   root 11 B + group NoMDEntries (32 B/entry:
                                                  │                 price · size · SecurityID · RptSeq · NumberOfOrders · MDPriceLevel · action · type)
                                                  │    template 48  MDIncrementalRefreshTradeSummary48  (trades aggregated by price)
                                                  │    template 4   ChannelReset4 (ApplID = channel) · template 30 SecurityStatus30 · template 52 SnapshotFullRefresh52
                                                  └─ message 2 …
```
Channel = UDP destination port − 14000. Prices are int64 mantissas with a constant −9 exponent. Field offsets are
derived from CME's official `templates_FixBinary.xml`, never hand-typed.
</details>

## The data (read-only, on the lab VM)

Feb 1 – Apr 30 2025, deliberately covering the Feb-28 (Zelensky visit) and Apr-2 ("Liberation Day") stress windows.

| Channel | Port | What trades there | Status |
|---|---|---|---|
| **310** | 14310 | E-mini S&P 500 (ES, MES) | ES = SecurityID 5002, price-checked on two days |
| **382** | 14382 | NYMEX crude & refined: CL, HO, RB, BZ | in the capture; CL ID to confirm |
| **344** | 14344 | CBOT Treasuries: ZF, ZN, ZB, UB | ZF = 42002219 |
| **318** | 14318 | equity futures ex-ES: NQ, YM, RTY, MES, Bitcoin, Nikkei | NQ / YM / BTC price-checked |
| **386** | 14386 | natural gas & other non-crude energy futures (NG) | in the capture: 265,621 packets in the 2025-02-03 15:00 UTC file |
| **360** | 14360 | COMEX futures: GC, SI, HG | in the capture: 312,296 packets in that file |
| **314** | 14314 | FX futures: 6E, 6J, 6A, 6B, 6C, 6S | in the capture: 660,258 packets in that file |
| 312 / 340 / 316 / 326 / 342 | 14312 / … | CME rate futures; CBOT and CME commodity futures; crypto futures; CBOT equity index futures | present, not studied |

The capture is the **full Globex feed**: `run_all inventory` on the 2025-02-03 15:00 UTC file lists 55 channels
(futures and options of every complex; ES options on 311 alone are 16.8 % of its 50.4 M packets). The Dec-1 note
that only seven channels were captured, and that natural gas and COMEX were missing, was wrong: it came from a
handful of packets read off a screenshot. Do not repeat it.

Scope (frozen in the Dec-1 plan): **ES, CL and one rates contract as the Bund stand-in**, descriptive research, no alpha.
Full map, SecurityIDs and caveats: [`AGENTS.md §2`](AGENTS.md#2-map).

## Timeline

| Date | What happened |
|---|---|
| Oct 16 | first meeting — idea fixed: session-level liquidity clocks, futures, "not seeking alpha" |
| Oct 27 | team complete (4/4), capability docs exchanged, lanes agreed |
| Nov 10 | repo with data-safety guards; VM access path established; red lines from class |
| Dec 1 | final-week plan; **raw format decoded** (MDP 3.0 v13, MBPO 10 levels + MBO); channels mapped; **layers 0–3 of the pipeline built and tested**; AGENTS.md; bilingual docs |
| Dec 5–6 | first real-data bugs fixed; full-period ES extract finished; learned-book replay validated (D15–D20) |
| Dec 18–19 | research portal (5 tabs) and Yicheng Yang's contract-size ladder study merged; professor-feedback updates; session tables and Bitcoin clock results |
| Dec 19 | final submission mirrored to the course repository `uiuc-fin556-algo-market-micro-fall-2026/group_04` |

## Status & roadmap

**Final submission, 2026-12-19.**

- ✅ **Pipeline** — VM access · format & channel map · decoder · learned-book replay · 5-minute metrics · session labels · ES rolled ESH5 → ESM5 on 2025-03-17 · full-period extraction · tests + CI + data guard · runbook · decisions log · AGENTS.md · bilingual docs
- ✅ **Results** — session tables and liquidity clocks for Bitcoin (February 2025) against ES (February–April 2025): [`docs/results_liquidity_clocks.md`](docs/results_liquidity_clocks.md)
- ✅ **Research portal** — five tabs (Executive Signal Matrix, 01 CME Contract-Size Ladder, 02 Cross-Market Futures, 03 Options & Volatility, 04 Intraday Liquidity Clocks) and six themes: [`research-portal/README.md`](research-portal/README.md)
- ✅ **Contract-size ladder study** — Yicheng Yang's 60-day, 21-pair study (code, results, paper): [`research/ladders/`](research/ladders/README.md)
- ✅ **Professor-feedback updates** — CME Group naming, UIUC `/db_pcaps/` attribution, 08:30–15:00 CT US hours, China–US gaps, copper ex-VAT basis, lead-lag fix, BTCG5 distribution (`918589e`). The pipeline changes of `918589e` are deferred, see [`docs/decisions.md`](docs/decisions.md) D23.
- 📅 Final submission repository: [`uiuc-fin556-algo-market-micro-fall-2026/group_04`](https://github.com/uiuc-fin556-algo-market-micro-fall-2026/group_04)

## Research portal

The interactive portal lives in [`research-portal/`](research-portal/). From the repo root, run `bash research-portal/run_portal.sh`
and open http://127.0.0.1:8556 (`F1`–`F5` switch tabs; the top-right switcher picks one of six themes). All CME figures come from the
UIUC `/db_pcaps/` captures (February–April 2025); only small aggregated JSON files are committed. Rebuild steps:
[`research-portal/REPLICATION.md`](research-portal/REPLICATION.md).

## Team

| | Lane |
|---|---|
| **Mohak Tejas Doshi** (lead) | pipeline owner · analysis · report & final decisions · interface to the professor |
| **Jeff — Jiafeng Li** | data & VM · decoder, book replay, batch extraction · repo |
| **Yicheng Yang** | independent check of the numbers against raw messages |
| **Winston — Zi Wang** | finance review of figures and report |

Roles and meeting-minutes template: [`docs/team.md`](docs/team.md).

## Rules of the repo (short version — full text in [AGENTS.md](AGENTS.md))

0. **License: MIT** (see [LICENSE](LICENSE)) — our code only. Market data, vendor software and CME's schema files are
   not part of the repo and are not covered by it; the repo stays private until the professor's data audit.
1. **Never commit market data or donated/vendor software** (professor: "the FBI could show up at the door"). If it happens, do not force-push — tell the professor.
2. **Every number in the report is regenerable from a script here.** No hand-edited tables or figures.
3. Code reaches the VM by `git pull`; no tunnels around Guacamole; outputs live in `/student_work/<netid>/`.

## Quick start

```bash
git clone https://github.com/uiuc-fin556-algo-market-micro-fall-2026/group_04.git && cd group_04
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt numba zstandard
python -m pytest tests -q                               # tests, no data files needed
git config core.hooksPath .githooks                     # pre-commit: refuse data-like files (red line 1)
```

CI (`.github/workflows/ci.yml`) runs the tests and the data guard on every push and PR; after the bucket Parquet exists,
`python scripts/sanity_check.py --parquet <files>` runs the plan's sanity checks in one go, and
`python scripts/session_table.py --parquet <files> --symbol <symbol>` prints the session table (Asia / Europe / US hours).

Then follow [`docs/pipeline.md`](docs/pipeline.md) (on the VM, start with [`scripts/vm_setup.sh`](scripts/vm_setup.sh)).
The first results and the commands behind them are in [`docs/results_liquidity_clocks.md`](docs/results_liquidity_clocks.md)
(Bitcoin, February 2025, against ES).

```
├── AGENTS.md          rules of the road: red lines, map, layers, agent behaviour, status
├── src/mdp3/          CME MDP 3.0 decoder (numba), MBP book replay, 5-min metrics, session labels
├── src/pipeline/      command line: inventory · extract_file · build_buckets · run_all
├── src/analysis/      liquidity-clock figure + session tables (layer 4 starter)
├── notebooks/         01_liquidity_clocks.py — analysis starter with TODOs (percent script)
├── scripts/           vm_setup.sh · check_no_data.py (data guard) · sanity_check.py · session_table.py
├── .githooks/         pre-commit that runs the data guard (enable: git config core.hooksPath .githooks)
├── .github/workflows/ CI: tests + data guard on every push / PR
├── docs/              pipeline runbook, decisions log, results note, team roles, meeting minutes
├── research-portal/   research portal: 5 tabs, 6 themes (see research-portal/README.md)
├── research/ladders/  contract-size ladder price-discovery study: code, results, paper
├── tests/             pytest, synthetic data only
└── data/              local, gitignored — nothing in here is ever committed
```

Bilingual docs: English files are the source of truth; `*.zh-CN.md` are mirrors for Chinese readers.
