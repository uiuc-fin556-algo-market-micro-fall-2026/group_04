<!-- Template for REPORT.md. Numbers are {{Macro}} placeholders filled from paper/results/numbers.tex by
     paper/build/make_report.py; never type a number here by hand. -->
# Who discovers prices on a contract-size ladder?

**Group 4 — research track.** Activity, tick size and the midquote bias in CME futures.
Full paper: [`paper/main.pdf`](paper/main.pdf) · build notes: [`paper/README.md`](paper/README.md) · code: [`pipeline/`](pipeline/)

## Executive summary

CME lists many futures in several sizes on the same underlying and expiry. For example, there are the E-mini and Micro Nasdaq-100 contracts, four gold contracts from 100 ounces down to one ounce, and the standard and Micro Bitcoin contracts. We call one such set of sizes a *ladder*. Some small contracts have the same price tick as the large one; others have a tick two to five times coarser.

We measure how much of the price discovery the small contract contributes. The sample is {{NLadders}} ladders on {{NUnderlyings}} underlyings over {{NDays}} trading days (February 3 to April 30, 2025). For each ladder and day we fit a bivariate VECM on a 1 ms grid of exchange timestamps.

- **Leadership follows activity.** A tenfold rise in the small contract's share of notional volume raises its information share (IS) by {{BShareMidFETenfold}} with midquotes and by {{BShareMicFETenfold}} with microprices. Micro Nasdaq-100 trades {{VolRatioNQMNQ}} times as many contracts as the E-mini; its IS is {{ISNQMNQ}} (midquote) and {{ISmNQMNQ}} (microprice). Micro Bitcoin has the highest IS in the sample, {{ISBTCMBT}}.
- **Coarse-tick small contracts look uninformative with midquotes.** Their midquote IS ranges from {{ISGCOneOZ}} to {{ISSixEESeven}}.
- **Much of that tick effect is a measurement artefact.** In a calibrated simulation both contracts are equally informed, yet a small contract quoting on a grid 2.5 times coarser gets a midquote IS of {{SimMidEqKTwoFive}} instead of one half. With a size-weighted microprice, the tick coefficient halves, from {{BTickMidFE}} to {{BTickMicFE}}; the change has a date-clustered t of {{DTickMicMidT}}.
- **What remains cannot be separated cleanly from activity.**
  - The fine-tick micro contract leads the coarse-tick one in gold ({{DmicMGCQO}}), silver ({{DmicSILQI}}) and copper ({{DmicMHGQC}}). In crude oil the gap is only {{DmicMCLQM}}, and in natural gas it reverses ({{DmicMNGQG}}).
  - With a spread control, the pooled microprice tick coefficient is {{BTickMicSp}} (Driscoll–Kraay t {{BTickMicSpDK}}). Without natural gas it is {{LooTickSpMicNoNG}} (t {{LooTickSpMicNoNGT}}).

## Team

Yicheng Yang (yy85) designed and built this track end to end: the C decoder and book builder, the pair statistics, the VECM estimator and regressions, the simulation, the paper and this report. The team's roles and contributions are in the repository's `README.md` (Team and contributions) and `docs/team.md`.

## Data

These are the professor's CME Globex MDP 3.0 packet captures on the course VM: Feed A, February to April 2025. We use incremental book updates (market by price, ten levels), trade summaries, order-level records (market by order), security status, channel resets and instrument definitions. No market data leave the VM or enter this repository; only aggregated statistics do (see `scripts/check_no_data.py`, `ALLOW`).

The study's contract list, built from the instrument definitions in the capture, does not include every expiry: the February Bitcoin and Ether contracts and the March crude oil, natural gas and copper contracts are missing from it. On the affected dates the ladder uses the next expiry; the paper's data section and robustness checks report this.

## Pipeline

| Step | Program | What it does |
|---|---|---|
| decode | `pipeline/src/mdp3x.c` | reads the pcaps and checks per-channel sequence numbers. It extracts book, trade, MBO, status and definition records for the ladder instruments. Message layouts are generated from CME's SBE schema (`pipeline/schema/`). |
| book | `pipeline/src/mdp3book.c` | rebuilds each instrument's book from incremental updates, with per-level validity flags and gap handling |
| pair | `pipeline/src/pairlab.c` | puts each ladder on 1/10/100/1000 ms grids and computes the VECM sufficient statistics for the midquote and the microprice |
| estimate | `pipeline/analysis/pairrep.py`, `paperstats.py` | VECM; Hasbrouck IS bounds, Gonzalo–Granger CS, Putniņš ILS; ladder-day regressions with date-clustered and Driscoll–Kraay errors; leave-one-out; moving-block bootstrap |
| paper | `paper/build/*.py` | every table and every number in the text is generated (`results/numbers.tex`, indexed in `results/EVIDENCE_INDEX.md`) |

The C programs need only `cc` (gcc 11 on the VM) and `zstd`. The Python code uses only the standard library.

## Method

For each ladder (large contract B, small contract S) and session date, we select the expiry that has the largest B volume. We fit a bivariate VECM on a 1 ms grid of exchange timestamps and report the midpoint of the Hasbrouck IS bounds, together with CS and ILS. We do this twice: once with midquotes and once with a size-weighted microprice.

A Monte Carlo (`paper/sim/midquote_bias.py`) calibrates how much IS a coarse tick removes mechanically when S and B are equally informed. It runs the same estimator as the data.

## Results

![IS vs notional share](paper/figures/f1_share.png)
*Information share of S against its notional share, one point per ladder.*

![Fine minus coarse tick](paper/figures/f2_paired.png)
*Fine-tick minus coarse-tick small contract against the same large contract: midquotes vs microprices, with the gap the simulation produces mechanically.*

![Simulation](paper/figures/f3_sim.png)
*Simulated IS of S against the tick ratio: equally informed (left) and less informed (right).*

![Daily series](paper/figures/f4_series.png)
*Daily IS of Micro Bitcoin and Micro Nasdaq-100. The Bitcoin share moves from {{ISPreBTCMBT}} before the February contract expires to {{ISPostBTCMBT}} after it, when the sample switches from the second month to the front month.*

## Robustness

The full results are in Table 7 of the paper. The checks cover:

- regular trading hours only;
- other lags and grids;
- dropping one underlying at a time;
- front-month contracts only (from March 3);
- midquote vs microprice.

The share result and the midquote–microprice gap are stable across these checks. The sign of the remaining tick effect is not.

## Limitations

- {{NDays}} trading days. Bitcoin shows that the answer can depend on the contract month.
- IS is only partly identified when both contracts update almost at once, as in the S&P 500 ladder (ES–MES midquote IS {{ISESMES}}).
- The microprice has its own noise, so the simulation brackets the bias rather than removing it.
- The tick effect is identified within only five underlyings. In the one where activity is matched (natural gas), it points the other way.
- There are no trader identities.

## Lessons learned

*To be written by the team:*

- the SBE schema as the single source of message layouts;
- why we compare against a simulation rather than trusting midquote IS;
- how the leave-one-out check overturned a pooled claim;
- and the missing-expiry discovery.

## Future work

- Longer samples across several contract months.
- Trader-type data (e.g. CFTC large-trader reports), to tell who trades the micro contracts.
- An activity-matched design for the tick effect.
- The liquidity-clock link: does the small contract's share move with the session clock?

## Reproducibility

```bash
# on the VM (the data never leave it): see pipeline/scripts/stage8.sh for the exact job list
bash research/ladders/pipeline/scripts/build.sh
# local, from the aggregated results only
cd research/ladders/paper
python3 build/make_tables.py && python3 build/make_figures.py && python3 build/check_macros.py
python3 build/make_report.py            # regenerates this file from the template
pdflatex main && bibtex main && pdflatex main && pdflatex main
```

## Use of AI

The data pipeline, the analysis code and a first draft of the text were produced with substantial help from an AI assistant (Claude, Anthropic), working under the author's direction. The author is responsible for all content and errors.
