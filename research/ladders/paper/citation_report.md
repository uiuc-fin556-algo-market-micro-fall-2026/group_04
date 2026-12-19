# Citation verification report — `references.bib`

Run date: 2026-12-04. Procedure: cite-verify skill (search, then check existence in two or more independent sources, then fetch BibTeX by DOI content negotiation, then check the claim against the abstract or text). All requests used an anonymous User-Agent with no e-mail address.

**Totals (41 keys): VERIFIED 38 · CORRECTED 3 · FAILED 0.** No CrossRef record has a retraction, correction or erratum relation (`update-to` / `relation` are empty for all 39 DOIs).

Status meaning: **VERIFIED** means the work exists and the bibliographic details you gave were right. Where you left a field out, it was filled in from the record. **CORRECTED** means at least one detail you gave was wrong or pointed to a different work. **Claim** is a separate column: ✓ means it matches, ◐ means it matches with a caveat, ✗ means it is not supported. Several VERIFIED entries have a ◐ or ✗ claim.

Source codes: **CR** = CrossRef API · **CN** = doi.org BibTeX content negotiation · **S2** = Semantic Scholar · **OA** = OpenAlex · **RP** = IDEAS/RePEc record (publisher-fed) · **AX** = arXiv · **DC** = DataCite · **WEB** = official or publisher web page · **TXT** = full text read (pdftotext).

## Corrections that change what the paper may claim (read first)

1. **ma2025: wrong paper.** DOI 10.1111/ajae.12479 (AJAE 107(1):125–151) resolves to Ma & Serra, *"Is liquidity provision informative? Evidence from agricultural futures markets"*. That paper studies limit-order informativeness in CME corn, soybean and wheat **futures only** (Jan 2019–Jun 2020). It has nothing on options or tick size, so it does **not** support the claim. The work that does is Ma & Serra, *"Tick size and price discovery: Futures-options evidence"*. It is an **unrefereed working paper**: NCR-134/NCCC-134 conference paper, Chicago, April 14–15, 2025 (AgEcon Search, DOI 10.22004/ag.econ.378997), also SSRN 5041091 (2024). I found no journal version (CrossRef, OpenAlex and web search). The key now points to this paper. **What the paper finds (abstract):** in CME **corn and soybean** (not wheat), the futures tick is twice the options tick, which often produces one-tick quoted spreads in futures. With the looser tick constraint, and despite thin and costly trading, **options are more informative than futures on average**. **Price-improving option quotes** add information to prices, which suggests an unconstrained tick may improve price discovery. Suggested wording: "options, whose tick is half the futures tick, are on average more informative than futures (Ma and Serra, 2025, working paper)." Avoid "contribute strongly", avoid "grain markets" in general (corn and soybean only), and do not present it as peer-reviewed.
2. **stoikov2018: the "(size-weighted mid)" gloss is wrong.** The abstract says the micro-price is a better short-term predictor than **both the mid-price and the weighted mid-price**. The micro-price is therefore *not* the size-weighted mid. It is an estimator of the expected future mid conditional on the imbalance and spread state. Rewrite as: "the micro-price predicts short-horizon prices better than the mid or the size-weighted mid."
3. **huth2014: drop "smaller relative tick".** Supported: "the most liquid assets (short intertrade duration, narrow bid/ask spread, small volatility, high turnover) tend to lead" (abstract). Contradicted: the tick-size part. In the arXiv version (1111.7103, discussion of Table 3, "Discriminatory power of liquidity indicators"), the authors write that tick size and trade-through probability "do not seem to play any direct role in determining who leads or lags". I checked the arXiv preprint, not the typeset journal version.
4. **fleming2024: cite the published version, and be precise.** NY Fed Staff Report 886 (Apr 2019, rev. Apr 2022; earlier titles "Tick Size Change and Market Quality in the U.S. Treasury Market" and "Minimum Price Increment, Competition for Liquidity Provision, and Price Discovery") was published as *Management Science* 70(1):332–354 (2024). The claim matches, with one caveat on mechanics. After the **2-year note's** cash tick cut (19 Nov 2018), short-run price discovery moved **toward the cash market**. It moved back when the **2-year futures** tick was cut eight weeks later. The authors read this as the finer grid letting traders act on small signals.
5. **Nuances that do not need a correction but should be reflected in the wording:**
   - **hasbrouck2003**: the E-mini leads for the **S&P 500 and Nasdaq-100**. For the S&P 400 MidCap, price discovery is shared between the regular futures and the ETF.
   - **hasbrouck2021**: the evidence is from **US equities** (IBM, NVDA; direct feeds vs. SIP, listing vs. non-listing exchanges). Information shares that are "essentially indeterminate at 1-s resolution become much more distinct at higher resolutions". That supports fine sampling. Note the tension with **yan2010**, whose abstract warns that IS estimated at high sampling frequencies "may be distorted by transitory frictions".
   - **yan2010**: they show that IS and CS both reflect noise and liquidity shocks, and that combining CS with IS separates the two. The *name* "information leadership share" comes from **putnins2013**, so do not attribute it to Yan and Zivot.
   - **robert2011**: the observed price is not simply a rounded efficient price. A price change on the tick grid happens only when the latent efficient price leaves an "uncertainty zone" around the mid-tick. "Discretised" is safer than "rounded".
   - **budish2015**: the ES–SPY numbers are not in the abstract. In the 2013 NBER working-paper version (Section 5), the median ES–SPY arbitrage duration fell "from a median of 97 ms in 2005 to a median of 7 ms in 2011". I did not check the typeset QJE pages.
   - **aquilina2022**: the data are **FTSE 100 / LSE equities**: about one race per minute per symbol; the modal race lasts 5–10 microseconds.
   - **fassas2021**: the result covers a **3-month** sample shortly after launch: micros "contribute approximately equal amounts" to price discovery as E-minis.
   - **pati2022**: MBT contributes "approximately equal or slightly greater proportion to price discovery" than BTC. **chen2024** finds the opposite: "BTC dominates MBT futures in price discovery". They say so explicitly ("in contrast to recent findings in the literature"). Present the two as conflicting evidence.
   - **baur2019**: the spot price leads both CBOE and CME futures. **entrop2020**: the shares vary over time (Dec 2017–Mar 2019), driven mainly by relative trading costs and volume.

## Per-key results (one line per key)

- **hasbrouck1995**: VERIFIED. JF 50(4):1175–1199, doi 10.1111/j.1540-6261.1995.tb04054.x. Sources: CR, CN, S2, OA. Claim ✓/◐: the abstract defines the information share. The upper/lower bounds from orderings come from the body of the paper and are confirmed by the grammig2013 and lien2009 abstracts ("merely provides upper and lower bounds").
- **gonzalo1995**: VERIFIED. JBES 13(1):27–35, doi 10.1080/07350015.1995.10524576. Sources: CR, CN, OA, RP. Claim ✓: the abstract gives the common-factor identification, and the lien2009 abstract names it the "Gonzalo–Granger permanent–transitory decomposition".
- **yan2010**: VERIFIED. JFM 13(1):1–19 (2010; online 2009), doi 10.1016/j.finmar.2009.09.003. Sources: CR, CN, OA, RP (abstract). Claim ◐: see nuance above (ILS name belongs to Putniņš).
- **putnins2013**: VERIFIED. JEF 23:68–83, doi 10.1016/j.jempfin.2013.05.004. Sources: CR, CN, OA, RP (abstract). Claim ✓: ILS combines IS and CS, and IS/CS are biased when noise levels differ.
- **hasbrouck2003**: VERIFIED. JF 58(6):2375–2400, doi 10.1046/j.1540-6261.2003.00609.x. Sources: CR, CN, OA, RP. Claim ◐: true for S&P 500 and Nasdaq-100, not for MidCap.
- **kurov2004**: VERIFIED. JFQA 39(2):365–384, doi 10.1017/S0022109000003112. Sources: CR, CN, S2, OA. Claim ✓: "price discovery appears to be initiated in the E-mini".
- **ates2005**: VERIFIED. Title filled in: "Information transmission in electronic versus open-outcry trading systems: An analysis of U.S. equity index futures markets", JFutM 25(7):679–715, doi 10.1002/fut.20160. Sources: CR, CN, S2, OA. Claim ✓: E-mini contribution greater than regular futures since Sept 1998.
- **hasbrouck2021**: VERIFIED. JFEc 19(3):395–430 (2021; online 2019), doi 10.1093/jjfinec/nbz027. Sources: CR, CN, OA, RP. Claim ◐: see nuance (equities; tension with yan2010).
- **fassas2021**: VERIFIED. J. Derivatives 29(1):70–94, doi 10.3905/jod.2021.1.131. Sources: CR, CN, S2, OA. Claim ✓ (3-month sample after launch).
- **pati2022**: VERIFIED. Title filled in: "Informativeness of CME Micro Bitcoin Futures in Pricing of Bitcoin: Intraday Evidence", FRL 49:103084, doi 10.1016/j.frl.2022.103084. Sources: CR, CN, S2, OA, RP (abstract). Claim ✓ (Hasbrouck IS and Lien–Shrestha MIS).
- **chen2024**: VERIFIED. Title filled in: "Time-varying price discovery in regular and microbitcoin futures", JFutM 44(1):103–121 (2024; online Oct 2023), doi 10.1002/fut.22466. Sources: CR, CN, S2, OA. Claim ✓: BTC dominates MBT; MBT is 1/50 of BTC.
- **ma2025**: **CORRECTED**. The supplied AJAE DOI is a different paper. The entry now points to "Tick size and price discovery: Futures-options evidence", NCCC-134 2025 conference paper, doi 10.22004/ag.econ.378997 (DataCite), SSRN version 10.2139/ssrn.5041091 (2024), stored as `@misc`. Sources: DC (+abstract), CN (DataCite BibTeX), CR (SSRN record), WEB (AgEcon Search record page in browser). Claim ✓ for the new entry (options more informative than futures; tick constraint), ✗ for the originally supplied DOI. See item 1.
- **fleming2024**: **CORRECTED**. Changed from NY Fed Staff Report 886 (2019) to *Management Science* 70(1):332–354 (2024), doi 10.1287/mnsc.2022.4663. Sources: CR, CN, S2, OA, WEB (NY Fed SR 886 page confirms same paper). Claim ✓ (see item 4).
- **stoikov2018**: VERIFIED. QF 18(12):1959–1966, doi 10.1080/14697688.2018.1489139. Sources: CR, CN, S2, OA. Claim ✗ as worded ("size-weighted mid"); ✓ once rewritten (item 2).
- **gould2016**: VERIFIED. MML 2(2):1650006, doi 10.1142/S2382626616500064. Sources: CR, CN, OA, AX (1512.03492). Claim ✓: logistic fits give a "considerable improvement" for large-tick and a "moderate improvement" for small-tick stocks (10 Nasdaq stocks).
- **cartea2018**: VERIFIED. AMF 25(1):1–35, doi 10.1080/1350486X.2018.1434009. Sources: CR, CN, S2, OA. Claim ✓: volume imbalance predicts the sign of the next market order and price changes right after it.
- **harris1994**: VERIFIED. RFS 7(1):149–178, doi 10.1093/rfs/7.1.149. Sources: CR, CN, S2, OA. Claim ✓: a binding minimum tick widens spreads and raises quoted size.
- **yao2018**: VERIFIED. RFS 31(6):2157–2183, doi 10.1093/rfs/hhy002. Sources: CR, CN, OA, RP. Claim ✓.
- **ohara2019**: VERIFIED. RAPS 9(1):47–90 (2019; online Dec 2018), doi 10.1093/rapstu/ray009. Sources: CR, CN, OA, RP. Claim ✓.
- **robert2011**: VERIFIED. JFEc 9(2):344–366 (2011; online 2010), doi 10.1093/jjfinec/nbq023. Sources: CR, CN, S2, OA. Claim ◐ ("discretised", not "rounded").
- **dayri2015**: VERIFIED. MML 1(1):1550003, doi 10.1142/S2382626615500033. Sources: CR, CN, S2, OA. Claim ✓: for large-tick assets the spread is almost always one tick, motivating an "implicit spread" and an optimal tick size.
- **huth2014**: VERIFIED. JEF 26:41–58, doi 10.1016/j.jempfin.2014.01.003. Sources: CR, CN, S2, OA, AX+TXT (1111.7103). Claim ◐/✗: the liquidity part ✓, the tick part contradicted (item 3).
- **budish2015**: VERIFIED. QJE 130(4):1547–1621, doi 10.1093/qje/qjv027. Sources: CR, CN, S2, OA, RP, TXT (2013 NBER version). Claim ✓ (97 ms → 7 ms median ES–SPY duration).
- **aquilina2022**: VERIFIED. QJE 137(1):493–564 (2022; online Sept 2021), doi 10.1093/qje/qjab032. Sources: CR, CN, OA, RP. Claim ✓ (LSE equities).
- **brogaard2014**: VERIFIED. RFS 27(8):2267–2306, doi 10.1093/rfs/hhu032. Sources: CR, CN, S2, OA. Claim ✓: HFTs trade "in the direction of permanent price changes".
- **baur2019**: VERIFIED. JFutM 39(7):803–817, doi 10.1002/fut.22004. Sources: CR, CN, S2, OA. Claim ✓: "the spot price leads the futures price".
- **grammig2013**: VERIFIED. JFQA 48(2):459–488, doi 10.1017/S0022109013000215. Sources: CR, CN, S2, OA. Claim ✓: tail dependence identifies unique information shares.
- **lien2009**: VERIFIED. JFutM 29(4):377–395, doi 10.1002/fut.20356. Sources: CR, CN, S2, OA. Claim ✓: the MIS gives "a unique measure of price discovery instead of the upper and lower IS bounds".
- **dejong2002**: VERIFIED. JFM 5(3):323–327, doi 10.1016/S1386-4181(02)00028-9. Sources: CR, CN, S2, OA, RP. No claim attributed (no abstract exists).
- **baillie2002**: VERIFIED. JFM 5(3):309–321, doi 10.1016/S1386-4181(02)00027-7. Sources: CR, CN, S2, OA, RP. No claim attributed.
- **lehmann2002**: VERIFIED. JFM 5(3):259–276, doi 10.1016/S1386-4181(02)00025-3. Sources: CR, CN, S2, OA, RP. No claim attributed.
- **newey1987**: VERIFIED. Title and pages filled in: "A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix", Econometrica 55(3):703–708, doi 10.2307/1913610. Sources: CR, CN, OA, RP. HAC ✓.
- **driscoll1998**: VERIFIED. REStat 80(4):549–560, doi 10.1162/003465398557825. Sources: CR, CN, S2, OA. ✓ (robust to cross-sectional and temporal dependence as T grows).
- **kunsch1989**: VERIFIED. Ann. Statist. 17(3):1217–1241, doi 10.1214/aos/1176347265. Sources: CR, CN, S2, OA. ✓ (block jackknife and block bootstrap for stationary sequences).
- **karagozoglu1999**: VERIFIED. Financial Review 34(4):75–94, doi 10.1111/j.1540-6288.1999.tb00470.x. Sources: CR, CN, S2, OA. Claim ✓: SFE SPI cut to 1/4 size → higher volume; BAB doubled → lower volume; spread results ambiguous.
- **bjursell2010**: VERIFIED. JEF 17(5):967–980, doi 10.1016/j.jempfin.2010.08.003. Sources: CR, CN, S2, OA, RP (abstract). Claim ✓: after splits, trading frequency rises and drives higher daily volatility; the reverse after a reverse split.
- **huang2001**: VERIFIED. JFQA 36(4):503–522, doi 10.2307/2676222. Sources: CR, CN, S2, OA, RP. No claim attributed (abstract: LSE dealer market vs NYSE; market characteristics endogenous to structure).
- **goldstein2000**: VERIFIED. JFE 56(1):125–149, doi 10.1016/S0304-405X(99)00061-6. Sources: CR, CN, S2, OA. No claim attributed (no abstract in any source).
- **entrop2020**: VERIFIED. JFutM 40(5):816–837, doi 10.1002/fut.22101. Sources: CR, CN, S2, OA. Claim ✓.
- **cme_mdp3**: **CORRECTED**. The wiki has no page titled "MDP 3.0 — Market by Order and Market by Price". The entry now uses the official page **"MDP 3.0 - Book Management"** (CME Group Client Systems Wiki). That page covers MBP, MBO Full Depth and MBO Limited Depth, and its child pages are "MDP 3.0 - Market by Price - Book Management" and "MDP 3.0 - Market by Order - Book Management". URL: https://cmegroupclientsite.atlassian.net/wiki/spaces/EPICSANDBOX/pages/457223312/MDP+3.0+-+Book+Management. It returns HTTP 200; the Confluence API reports status "current", version 3, last updated 2025-01-10, so year = 2025 is supported. Sources: WEB, Confluence REST API.
- **cme_micro**: VERIFIED. "Micro Gold Futures Contract Specs" (CME Group), canonical URL https://www.cmegroup.com/markets/metals/precious/e-micro-gold/specs. The `...e-micro-gold.contractSpecs.html` address redirects there. Opened in the browser on 2026-12-04 because scripted access gets HTTP 403. Page lists: contract unit 10 troy ounces; minimum price fluctuation 0.10 per troy ounce = $1.00; Globex code MGC; COMEX Rulebook Chapter 120. The page lists Micro Gold only (no family table) and has no publication date; year = 2025 is kept as you specified.

## Changes made to the content-negotiated BibTeX (formatting and data fixes)

The skill's rule is to paste the negotiated entry unchanged. Your instructions require normalisation, so every deviation is listed here. Each substantive change is backed by a second programmatic source.

- **All entries.** Applied to every entry:
  - Key renamed.
  - Fields reduced to author/title/journal/year/volume/number/pages/doi; ISSN, url, publisher and month dropped.
  - Page ranges written with `--`; leading "The" dropped from journal names; `&amp;` changed to `\&`.
  - Proper nouns and acronyms braced: {U.S.}, {E-Mini}, {Micro E-Mini}, {CME}, {Micro Bitcoin}, {Bitcoin}, {Treasury}, {NYSE}.
  - Unicode changed to LaTeX accents: Putni{\c{n}}{\v{s}}, T{\=a}lis, {\'A}lvaro, Fr{\'e}d{\'e}ric.
  - Titles kept in the published capitalisation. "bitcoin" stays lowercase where the published title has it in lowercase.
- **Year set to the volume (print) year; the negotiated record used the online date.**
  - hasbrouck2021: 2019 → 2021 (CR published-print 2021-10; RP y:2021).
  - chen2024: 2023 → 2024 (CR published-print 2024-01).
  - ohara2019: 2018 → 2019 (CR published-print 2019-06; RP y:2019).
  - robert2011: 2010 → 2011 (CR published-print 2011-04; S2 2011).
  - aquilina2022: 2021 → 2022 (RP y:2022). CR's issue print date of 2021-12-24 is the posting date of the Feb-2022 issue.
- **Incomplete pages completed.**
  - newey1987: 703 → 703--708 (RePEc handle p:703-08).
  - huang2001: 503 → 503--522 (S2 and RePEc).
- **Malformed author fields fixed.**
  - hasbrouck1995: "HASBROUCK, JOEL" → "Hasbrouck, Joel".
  - baillie2002: "Geoffrey Booth, G." → "Booth, G. Geoffrey" (CR given/family mis-split; OA "G. Geoffrey Booth").
  - goldstein2000: "A. Kavajecz, Kenneth" → "Kavajecz, Kenneth A." (OA).
  - kunsch1989: "Kunsch" → "K{\"u}nsch" (OA and S2).
  - chen2024 and ma2025: U+2010 hyphens replaced.
  - O'Hara and O'Neill: curly apostrophes made straight.
- **Title artefacts.**
  - budish2015: trailing " *" (footnote marker in CR) removed.
  - aquilina2022: curly quotes changed to ``Arms Race''.
  - harris1994: "Bid–Ask" written as "Bid--Ask".
  - huth2014: em dash written as `---`.
- **Volume and number.** gould2016 / dayri2015: "02"/"01" → 2/1.
- **Elsevier continuous-pagination volumes.** putnins2013, pati2022 and huth2014 have no issue number, so no `number` field. pati2022 uses its article number 103084 as `pages`.

## Automated audit

`~/.claude/skills/cite-verify/scripts/verify_bib.py references.bib` gave: 38 OK (CrossRef title Jaccard = 1.00 for all), 0 MISMATCH, 1 UNVERIFIABLE, 2 MANUAL. Exit 0.

- **ma2025 (UNVERIFIABLE).** The script sends only arXiv DataCite DOIs to DataCite, so it could not check this DOI. I verified it by hand through the DataCite API, doi.org content negotiation and the AgEcon Search record page.
- **cme_mdp3 and cme_micro (MANUAL).** Both were checked in the browser, and the wiki page also through the Confluence API, as described above.

The file also compiles cleanly with natbib + plainnat (pdflatex/bibtex test build, no warnings).
