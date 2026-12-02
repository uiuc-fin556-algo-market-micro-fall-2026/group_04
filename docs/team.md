# Team roles

[简体中文](team.zh-CN.md) | **English**

Group 4 — Session-Level Liquidity Clocks. Roles follow the final-week plan (Mohak, Dec 1) and each member's
capability document; the data lane is the one that must run first, so it is spelled out in more detail.

| Member | Lane | Delivers |
|---|---|---|
| Mohak Tejas Doshi (lead, mtdoshi2) | pipeline owner, report, final decisions, interface to the professor | analysis on the bucket Parquet (layer 4), report + slides (layer 5), checkpoints, sit-reps |
| Jeff — Jiafeng Li (jiafeng4) | data + VM + batch jobs + repo | VM access, decoder, book replay, extraction to Parquet (layers 0–3, `src/mdp3`, `src/pipeline`), keeps the batch jobs running, repo hygiene |
| Yicheng Yang (yy85) | independent check on the numbers | hand-checks a few book / spread / volume numbers against raw messages; reviews the data profile |
| Winston — Zi Wang (ziw5) | finance review | reviews figures and the report for finance errors (relative vs absolute spread, session definitions, limitations) |

Rules of engagement (from the plan and the course):

- One shared repo is the source of truth; feature branches, pull requests to `main`.
- Scope is frozen: 2–3 contracts (ES, CL, a rates contract as the Bund stand-in) and the date range in the data.
  Anything we cannot finish in the time left is out.
- Every number in the report comes from a script in the repo and can be regenerated.
- We validate one contract for one day before scaling to everything; the person who checks a number is not the one
  who produced it.
- Crypto and China data are dropped unless already collected.
- Working language of the repo, Discord and the report is English; `*.zh-CN.md` files are mirrors for Chinese readers.
- Meetings are recorded; the lead writes minutes every time; a full-team check-in every 3.5 days (Tue night and
  weekend checkpoints go to the professor).

# Meeting minutes template (copy once per meeting)

- Date / start–end:
- Attendance (who joined / left when):
- What each person finished since last time:
- Plan for the next 3.5 days:
- Recording link:
