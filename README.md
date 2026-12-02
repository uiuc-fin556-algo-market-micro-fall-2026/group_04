# FIN 556 Team Project — Session-Level Liquidity Clocks

**English** | [简体中文](README.zh-CN.md)

> Group 4 · how liquidity (bid-ask spread, depth at the best prices, order-book imbalance, realised volatility)
> moves across the Asian, European and US sessions for CME Globex futures. Descriptive research, not a strategy.
> Data: CME Globex MDP 3.0 pcaps on the lab VM (read-only) · Python 3.10+ · check-ins Tue night + weekend.

## 🔴 Red lines (Prof. Lariviere, 11/10 and 11/17 — non-negotiable)

1. **Never commit market data or donated/vendor software.** "The FBI could show up at the door" — it has happened.
2. **Every number in the report is regenerable from a script in this repo.** No hand-edited tables or figures.
3. If data does slip in, deleting and force-pushing does **not** help (history keeps it) — tell the professor immediately so it can be purged.
4. **No reverse tunnels around Guacamole.** Work on the VM happens on the VM; code gets there by `git pull`.
5. Keep the repo small: code and docs only. `data/`, `*.pcap`, `*.zst`, `*.npz`, `*.parquet` are gitignored and stay that way.

The full rules, the data map and the layer-by-layer checks are in [AGENTS.md](AGENTS.md) — read it before touching anything (humans and coding agents alike).

## Quick start

```bash
git clone git@github.com:FIN-556-Group4/fin556-team-project.git && cd fin556-team-project
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt numba zstandard
python -m pytest tests -q                               # 18 tests, no data files needed
```

On the lab VM use [scripts/vm_setup.sh](scripts/vm_setup.sh) instead (it puts `HOME`, the venv and the clone under
`/student_work/<netid>/`, because `/home` is full). The runbook for everything after that is [docs/pipeline.md](docs/pipeline.md).

## Layout

```
├── AGENTS.md          # rules of the road: red lines, map, layers, agent behaviour, status
├── src/mdp3/          # CME MDP 3.0 decoder (numba), MBP book replay, 5-min metrics, session labels
├── src/pipeline/      # command line: inventory · extract_file · build_buckets · run_all
├── scripts/           # one-off scripts (vm_setup.sh, ...)
├── notebooks/         # exploratory analysis (clear outputs before committing)
├── docs/              # pipeline runbook, team roles, meeting minutes, checkpoints
├── tests/             # pytest, synthetic data only
└── data/              # local, gitignored placeholder — nothing in here is ever committed
```

Bilingual docs: English files are the source of truth; `*.zh-CN.md` are mirrors for Chinese readers. Update both, or
say in the PR that the mirror lags.

## Data

- Raw CME Globex pcaps (`dc3-glbx-a-*.pcap.zst`, Feb 1 – Apr 30 2025, 7 channels of Feed A per file, ≈388 GB/day)
  live on the lab VM at `/db_pcaps/glbx_pcaps/` — read-only, never downloaded. NASDAQ ITCH and IEX DEEP are on the same
  VM but not used by this project.
- Everything the pipeline produces (entries `.npz`, bucket `.parquet`, coverage `.json`) goes to `/student_work/<netid>/`.
- Contracts and their SecurityIDs are listed in [AGENTS.md §2](AGENTS.md#2-map); IDs for CL and ZN are still open.

## Weekly cadence (professor's requirement)

- **Tuesday night**: checkpoint #1 (team lead → professor) · **Fri/Sat/Sun morning**: checkpoint #2 · full-team check-in every 3.5 days.
- Meetings are recorded; the team lead writes minutes (who did what / next 3.5 days) — template in [docs/team.md](docs/team.md).

## Pipeline in one line

`pcap.zst → extract (numba, 1.4–5 M pkt/s) → entries/*.npz → MBP book replay (coverage-aware) → 5-minute buckets
(spread, depth, imbalance, RV, volume, session labels) → Parquet → analysis → report`. Layers 0–3 are done and
tested; layers 4–5 (analysis, report) are next. Start at [docs/pipeline.md](docs/pipeline.md).
