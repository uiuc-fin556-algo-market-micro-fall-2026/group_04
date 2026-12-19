# F2 CME contract-size ladder

Run `python3 extract_cme_ladder.py --out ./results --workers 12` on fin556btvmcli with the built tools in `/student_work/ziw5/cme-ladder-price-discovery/pipeline`, Python 3, bash, zstd and bc. The script sets niceness to at least 10, uses temporary storage under `/student_work/ziw5`, and writes only the two JSON files to the destination. No market-data credentials are needed.

## Scope

The extractor reads template 54 futures definitions from the 13:30 and 13:40 UTC files on 2025-02-02. It uses the SecurityGroup, tick and display factor for each symbol. It streams all 144 calendar-day captures for 2025-02-04 from `/db_pcaps/glbx_pcaps` through mdp3x on ports 14340, 14360 and 14382, without MBO. mdp3book uses zero warmup and tail, a 1000 ms book grid and event output. Session dates use UTC plus two hours. Only the part of February 4 present in those files enters the estimates. The preceding evening is absent and 22:00 UTC onward belongs to February 5.

clock.py selects the highest-volume contract per root for February 4 among nearby candidates. These are April and June for Gold, March through May for Crude, and March and May for the others. The search excludes distant expiries. Each comparison uses matching maturities. One smaller tier per commodity keeps each Full row tied to one comparison. Micro takes priority over QO, QI, QC and QM. The separate 1OZ product is outside the original Gold comparison. Soybeans uses Mini XK, with a 5:1 ratio added in the pairs.tsv format because pairs_build.py lacks that pair.

Soymeal is absent from both JSON files. The Sunday futures asset scan found ZM and the TA group’s ZMT settlement product, with no identifiable smaller ZM equivalent. XK is a soybean contract. This finding applies to these definitions and date only.

## Reading the rows

pairlab consumes the event file. The estimates use the 1 ms grid and 20 lags, independently of the book grid. The extractor calls pairrep.py directly on V (midquote) and U (microprice) sufficient statistics. IS uses the midpoint of the two ordering bounds. CS and ILS use pairrep's component and information leadership shares. Each Full share equals one minus the smaller leg's share before rounding. Bias in percentage points is 100 times midquote IS less 100 times microprice IS for that leg.

Alpha is the error-correction coefficient for each equation in Full, smaller order. As in alpha_tstat.py, the t statistic divides alpha by the square root of residual sum of squares divided by residual degrees of freedom times element [1,1] of the inverse regressor cross-product matrix (zero-based). These are conventional OLS standard errors. A single day does not establish persistent leadership.

Volumes count contracts, without size adjustment. Multiply clock.py session_daily.tsv vol_per_h by 6, 6.5 and 6.5 respectively and round to integers. UTC windows are Asia 00:00–06:00, Europe 08:00–14:30 and US 14:30–21:00, end exclusive. These windows leave gaps and may include exchange breaks.

## Coverage and checks

| Commodity | Expiry | Full (SID) | Smaller (SID) | Unresolved counts, Full / smaller |
|---|---|---|---|---|
| Gold | Apr 2025 | GCJ5 (19604) | MGCJ5 (16654) | 47 / 40 |
| Silver | Mar 2025 | SIH5 (5556) | SILH5 (42007667) | 29 / 15 |
| Copper | Mar 2025 | HGH5 (19222) | MHGH5 (713843) | 4 / 0 |
| Crude | Mar 2025 | CLH5 (37014) | MCLH5 (42026449) | 33 / 41 |
| Soybeans | Mar 2025 | ZSH5 (760184) | XKH5 (549076) | 63 / 3 |

mdp3book qc.tsv shows zero gaps, holes, resets, backward report sequences and change/delete mismatches across all ten selected SIDs. Final bid and ask confidence masks were 3ff throughout the selected set. Crossed counts were zero except ZSH5 (157) and XKH5 (3). The Mini traded 2,218 contracts against 112,763 Full. Its limited activity and 27.1 pp sensitivity to price definition warrant caution. The ten thin product-days excluded by clock.py were partial February 5 observations.

Both fresh Gold rows matched the supplied portal values exactly at published precision and equaled the rows recomputed from smoke_test statistics. For example, GCJ5 had IS 0.644968, CS 0.7009, ILS 0.375384 and bias +10.5 pp. All 30 session counts matched independent sums of five-minute bucket volumes. Each pair's rounded IS, CS and ILS summed to one separately.

The staged VM run used 12 workers at reduced priority. Extraction took 387 seconds, book construction 32.90 seconds, clock analysis 0.54 seconds and pairlab 61.72 seconds. The initial extraction used the draft SID selection with XK grouped under ZS. mdp3x filters on SID and ignores the group. The book used the correct XK group from rediscovered definitions. The delivered script uses the discovered definitions throughout.
