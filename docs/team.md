# Team roles

Group 4 — Session-Level Liquidity Clocks. Roles follow the final-week plan (Mohak, Dec 1) and each member's
capability document (final contributions: `README.md`, Team and contributions); the data lane is the one that must run first, so it is spelled out in more detail.

| Member | Lane | Delivers |
|---|---|---|
| Mohak Tejas Doshi (lead, mtdoshi2) | pipeline owner, report, final decisions, interface to the professor | analysis on the bucket Parquet (layer 4), report + slides (layer 5), checkpoints, sit-reps |
| Jeff — Jiafeng Li (jiafeng4) | data + VM + batch jobs + repo | VM access, decoder, book replay, extraction to Parquet (layers 0–3, `src/mdp3`, `src/pipeline`), keeps the batch jobs running, repo hygiene |
| Yicheng Yang (yy85) | independent check on the numbers; research track on contract-size ladders | hand-checks a few book / spread / volume numbers against raw messages; reviews the data profile. Delivered in the end: Part II end to end, an independent C pipeline over the same pcaps (decoder, book builder, pair statistics), the 21-ladder price-discovery study with its econometrics, Monte Carlo, 15 test scripts and 23-page paper (`research/ladders/`), the data of the portal's ladder tab, a second route to the Part I clock numbers, and the final report in `README.md` with its figures, the project website and its QR code |
| Winston — Zi Wang (ziw5) | finance review; research portal and China–CME comparisons | reviews figures and the report for finance errors (relative vs absolute spread, session definitions, limitations). Delivered in the end: the five-tab China–CME research portal and its guide and replication runbook (`research-portal/README.md`, `research-portal/REPLICATION.md`), the VM CME extractors and China Tushare pipeline behind it, the China–CME futures and options comparisons (Part III, `docs/results_china_cme.md`), and the portal updates after the professor's feedback |

Rules of engagement (from the plan and the course):

- One shared repo is the source of truth; feature branches, pull requests to `main`.
- The Dec 1 plan froze the liquidity-clock scope at 2–3 contracts (ES, CL, a rates contract as the Bund stand-in).
  The final submission adds CME Bitcoin, Yicheng Yang's contract-size ladder study (`research/ladders/`) and the
  China–CME futures and options comparisons in the research portal (`research-portal/`), all over Feb–Apr 2025.
- Every number in the report comes from a script in the repo and can be regenerated.
- We validate one contract for one day before scaling to everything; the person who checks a number is not the one
  who produced it.
- CME Bitcoin and the collected China commodity futures and options are part of the final project (research portal);
  raw market data still never enters the repo.
- Working language of the repo, Discord and the report is English; the repository is English only (D24).
- Meetings are recorded; the lead writes minutes every time; a full-team check-in every 3.5 days (Tue night and
  weekend checkpoints go to the professor).

# Meeting minutes template (copy once per meeting)

- Date / start–end:
- Attendance (who joined / left when):
- What each person finished since last time:
- Plan for the next 3.5 days:
- Recording link:
