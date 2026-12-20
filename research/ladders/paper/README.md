# Who discovers prices on a contract-size ladder? — build

Every number in `main.tex` is a macro in `results/numbers.tex`; every table is generated. Nothing is typed by hand.

## Inputs (aggregated results only; no market data here)

| File | Produced by | Where it ran |
|---|---|---|
| `results/stage7_full_summary.md` | `../pipeline/analysis/pairrep.py` (stage 7) | course VM, `/student_work/yy85/stage7/pairrep/summary.md` |
| `results/paper_stats.md`, `results/series.tsv` | `../pipeline/analysis/paperstats.py` via `scripts/stage8.sh` | course VM, `/student_work/yy85/stage8/paper/` |
| `results/paper_stats_mar.md` | same script with `--from-date 2025-03-03` (base run only; front-month robustness row of Table 7) | course VM, `/student_work/yy85/stage8/paper_mar/` |
| `sim/out/main_sj0.6.tsv`, `sim/out/main_sj1.4.tsv`, `sim/out/calib.tsv` | `sim/midquote_bias.py` (Monte Carlo, synthetic) | local |

## Build

```
python3 build/make_tables.py     # tables/*.tex, results/numbers.tex, results/EVIDENCE_INDEX.md
python3 build/make_figures.py    # figures/*.pdf
python3 build/check_macros.py    # every macro used is defined (exit 1 otherwise)
python3 build/make_report.py     # ../REPORT.md from ../REPORT.template.md (numbers from results/numbers.tex)
pdflatex main && bibtex main && pdflatex main && pdflatex main
```

`references.bib` was built from DOIs and checked against two sources per entry; see `citation_report.md`.
`BANNED_NUMBERS.md` lists retired values that must not reappear.

## Simulation

```
python3 sim/midquote_bias.py sim/out                      # part A: calibration (calib.tsv)
python3 sim/midquote_bias.py sim/out --sj 0.6             # part B -> rename main.tsv to main_sj0.6.tsv
python3 sim/midquote_bias.py sim/out --sj 1.4 --reps 4    # part B -> main_sj1.4.tsv
```
It estimates the VECM with `../pipeline/analysis/pairrep.py`, the same code as for the data.
