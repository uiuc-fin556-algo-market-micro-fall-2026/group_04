# Decisions (short ADRs — the report's methods note grows from here)

[简体中文](decisions.zh-CN.md) | **English**

| # | Decision | Why | Consequences / open items |
|---|---|---|---|
| D1 | **Only Feed A was captured; the book is trusted only after ChannelReset4 / BookReset `J` / SnapshotFullRefresh52; an RptSeq gap invalidates it until the next reset. Coverage is reported next to every metric.** | `dc3-glbx-a-` = Feed A (Databento naming; `ab` is the arbitrated capture). Without Feed B, lost packets cannot be repaired. | Some days will show coverage dips; that is a finding about the data, not a bug. An A/B capture would cut gaps ~50× — ask the professor if one exists. |
| D2 | **Liquidity = outright levels only (MDEntryType 0/1); implied entries (E/F) are ignored.** | Implied quantity is not directly tradeable at that price. | Mentioned as a limitation for spreads, where implied liquidity matters. |
| D3 | **Depth means within the 10 levels of MBP10; metrics use L1 and L1–L5.** | The feed does not carry level 11+. | Stated in the report; "total depth" is never claimed. |
| D4 | **Sessions are defined in local cash-market time: Tokyo 09:00–15:00, London 08:00–16:30, New York 09:30–16:00. Figures use the Chicago clock (Globex's).** | The sample spans the US (Mar 9) and UK/EU (Mar 30) DST switches; fixed UTC hours would be wrong for three weeks. | The `session_name` column is exact; the bands in figures are a visual aid. |
| D5 | **Scope is frozen: ES, CL and one Treasury contract as the Bund stand-in; Feb–Apr 2025; descriptive, no alpha.** | Final-week plan (Dec 1); "anything we cannot finish is out". | SecurityIDs for CL and ZN still to confirm; the per-day secdef from the professor is the authority. |
| D6 | **Decoding is a numba kernel with a pure-Python fallback; offsets come from CME's official templates XML (v13 embedded, test-asserted).** | No C/C++ toolchain on the VM; numba needs none. Hand-typed offsets broke the first scanner on Dec 1. | 1.4 M pkt/s, 5.2 M with the channel filter; decompression is the bottleneck. |
| D7 | **Pipeline outputs never enter the repo: entries (`.npz`) and buckets (`.parquet` + `.coverage.json`) live in `/student_work/<netid>/`; the repo regenerates them.** | Red lines 1 and 2. | The report cites the commit/tag that produced each figure. |
| D8 | **English is the working language; `*.zh-CN.md` are mirrors.** | Half the team and the professor read English only. | Mirror lag is declared in the PR when it happens. |
| D9 | **Red lines are mechanisms, not memories: `.gitignore` + `scripts/check_no_data.py` + `.githooks/pre-commit` + CI.** | "The FBI could show up at the door" — and the Dec 1 lesson that screenshots lie. | Enable the hook once per clone: `git config core.hooksPath .githooks`. |
| D10 | **RV is quote-based: sqrt of summed squared log-returns of the mid between consecutive valid events in a bucket, in bp.** | Trade-based RV is sparse in the Asian session for some contracts. | Reported as such; trade-based RV can be added from the `trades` table if needed. |
