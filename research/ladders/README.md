# research/ladders — price discovery on contract-size ladders

[简体中文](README.zh-CN.md) | **English**

This folder is Group 4's research track. It asks which contract of a CME size ladder discovers prices first (E-mini vs Micro, GC/QO/MGC/1OZ, BTC vs MBT, …) and how much of the apparent tick-size effect comes from measuring with midquotes.

- [`REPORT.md`](REPORT.md) is the write-up in the course report format. It is generated: edit `REPORT.template.md` and run `paper/build/make_report.py`.
- [`paper/main.pdf`](paper/main.pdf) is the full paper.
- The research portal's F2 tab (`research-portal/`) shows the results interactively. Its data file `research-portal/portal/data/yicheng_study.json` is written by `paper/build/make_portal.py`.

It uses the same pcaps as the liquidity-clock track but runs its own decoder. That makes it an independent check on the shared numbers. It also covers the contracts the main track left out, NG and the COMEX metals (GC/SI/HG), which are in the capture.

## Layout

| Path | What |
|---|---|
| `pipeline/src/` | C decoder `mdp3x`, book builder `mdp3book`, pair/VECM statistics `pairlab`; also `evlab`, `mdp3q` and `mbostat` from earlier stages |
| `pipeline/analysis/` | Python, standard library only: `pairrep.py` (VECM, IS/CS/ILS), `paperstats.py` (regressions, bootstrap, leave-one-out), `pairs_build.py` (ladder definitions), `clock.py` (stage 2: liquidity clocks by session, usable as a cross-check of the main track's clock figure), and other earlier-stage scripts |
| `pipeline/scripts/` | VM batch jobs, stage by stage; `stage8.sh` produces the paper's inputs |
| `pipeline/tests/` | 15 test scripts with synthetic inputs and independent Python references |
| `paper/` | LaTeX source, generated tables and figures, `results/` (aggregated statistics only) and `sim/` (Monte Carlo) |

## Rebuild

```bash
bash research/ladders/pipeline/scripts/build.sh                     # needs cc and zstd
for t in research/ladders/pipeline/tests/test_*.py; do python3 "$t" || break; done
cd research/ladders/paper
python3 build/make_tables.py && python3 build/make_figures.py && python3 build/check_macros.py
python3 build/make_report.py
python3 build/make_portal.py                                        # F2 data of the research portal
pdflatex main && bibtex main && pdflatex main && pdflatex main
```

The VM runs that produce `paper/results/` are in `pipeline/scripts/stage7.sh` and `stage8.sh`. They read the pcaps in place and write under `/student_work/$USER/`; nothing they write enters the repository except the aggregated reports copied into `paper/results/`.

## Data rules

The rules are the same as in the rest of the repo (the team's AGENTS.md, red line 1): no market data, no pcaps and no extracted records. Four `.tsv` files are whitelisted in `scripts/check_no_data.py` (`ALLOW`). Each holds aggregated statistics, one row per ladder-day or per simulated design, with no prices, quotes, orders or feed timestamps.
