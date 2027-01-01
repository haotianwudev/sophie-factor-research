# Progress (newest first)

## 2027-01-01 — 0.16.0: the A shares tab (a factor library and a stock viewer)

- **Why:** the user's ask: a factor viewer and a stock viewer for A shares, in factor research.
- `ashares.py` (entry point `sophie_code.viewer_tabs`: `ashares`): the factor library (catalogue, zoo results, coverage, the Tushare
  data beside it, Tushare's indicators as one list) and one stock (who it is, factor values and ranks, the mix and families by month,
  price, cost distribution, reports as first published). Files only, cached by mtime; the pipeline writes the catalogue.
- **Verified:** `tests/test_ashares.py` (a made-up data folder: the library's joins, search by name and code, a stock's page, the
  fallback to the zoo's values, bad input, no NaN in the JSON); the full suite; both views rendered in headless Edge on the real data
  (600519.SH: 144 months, 0.1 s once read).
- **Next:** none.

## 2026-12-31 — the prompt no longer counts the research steps

- SOPHIE went from nine research steps to ten (a second opinion is step 8), so the test that a study waits for the earlier steps
  failed in sophie-code's CI: it looked for "step 2 of 9". It now checks the refusal without the total, so it holds with either core.
- The prompt says "the research steps", not "nine": the list and its count live in the core (`projects/steps.py`). No engine change.
- **Verified:** the full suite against the current core.
- **Next:** nothing open here.

## 2026-12-28 — 0.15.0: follows the nine research steps; layers are entries

- `factor_strategy` refuses to set up a strategy while its project is at steps 1 to 4 (SOPHIE's `projects/steps.py`); the prompt says which
  steps the tools cover. Projects without a step work as before.
- The Factors tab's layers are entries in `LAYERS` (`value` and `panel`) instead of one long if-chain. Needs SOPHIE 0.30.0 (plugin kit 3).
- **Verified:** the full suite; all 35 real layer panels compared with 0.14.1, the same.

## 2026-12-28 — 0.14.1: a fix from review

- A strategy opened from the project's own page keeps that project chosen (`?project=`).
- **Verified:** the full suite against the current core; the real viewer.

## 2026-12-28 — 0.14.0: the Factors tab shows one project at a time

- `ViewerTab(kind="factors")`: SOPHIE's project bar chooses the project (`?project=<slug>`). A project's wiki pages open in the tab; the
  holdings pages show for all projects, or for a project whose `views` name `13f`.
- Charts and badges come from the core, not a second copy. Needs SOPHIE 0.29.0 (plugin kit 2). No engine change.
- **Verified:** the full suite against the current core; every project in the real viewer.

## 2026-12-27 — 0.13.0: a paper record of copied 13F filers

**What changed**
- **`form13f/paper.py`**: records each chosen filer's largest stocks once a filing deadline has passed and follows them
  beside SPY, by filer and by group. Settings and names in `form13f/paper/paper.toml` on the user's machine.
- **Tool** `holdings_13f_paper`: records what is due, refreshes prices, shows the result. Safe to repeat.
- `sync.read_new_filings`: reading one filer's new filings from EDGAR, now shared by the watchlist sync and the record.

**No hindsight, by construction:** bought at the first close after the moment of recording; books never change; only the
newest quarter is recorded; prices of a stock Yahoo drops are kept.

**Verified:** 60 tests (4 new, offline: deadline day, a restatement, a purchase after the close, turnover costs, a missed
quarter, a vanished stock, wrong and missing tickers, funds). `--preview` on live data built the Q3 2026 books of all 23 filers.

**Not done:** no viewer page yet. The first real record is due 2027-02-17.

## 2026-12-26 — 0.12.0: do 13F winners keep winning? (rolling test, page, tool)

**What changed**
- **`form13f/follow.py`**: a strategy that each quarter ranks every filer on its past record, copies the best ones'
  largest stocks after the deadline, with costs. Settings in `DEFAULTS` or `follow.toml` (share followed, length of the
  record, rule); a new ranking rule is an entry in `RULES`. The rolling line picks its setting on the past only and is
  what passes or fails; `persistence()` gives how many filers win and for how long, beside luck.
- **Tool** `holdings_13f_follow` (reads; rerun=True tests again) and the Factors-tab page "13F: who keeps winning".

**Result (2014-2026, about 1,700 filers a year): FAILED.** Rolling Sharpe 0.29 against 0.67 for SPY (2019-08 to
2026-12); 0 of 35 settings beat SPY. 35% of copied books beat SPY's Sharpe in a year, 27% over five; streaks are as long
as luck gives. The page and the tool say so before any holding.

**Verified:** 56 tests (5 new, made-up filers: planted skill is found and passes, no skill shows no streaks, changing
the future changes no choice, costs and a failed company by hand); a second calculation written apart gives the same
Sharpe (0.288) and return (6.82%); the page read in the browser.

**Not done:** the inputs (`form13f/follow/*.parquet`) are made by study scripts outside this repo, so the strategy does
not roll into a new quarter by itself. Not worth building while it fails.

## 2026-12-26 — 0.11.1: a price request Yahoo refuses is no longer read as a delisted stock

- `panel.sources.fetch_prices`: yfinance logs a rate limit or timeout and returns nothing, exactly as for a dead ticker, so large
  downloads silently lost live stocks. Refused symbols are now asked again after a pause; SourceError if still refused.
- Verified: 51 tests (1 new, offline); a real download of 480 tickers that had lost 187 to refusals finished with none.

## 2026-12-26 — 0.11.0: Form 13F watchlist (what chosen firms bought and sold)

**What changed**
- **`form13f/`**, independent of the factor code (only `panel.sources._get` and `norm_symbol`): `store.py` parses the
  SEC's quarterly files and single EDGAR filings into the same Parquet tables, `cusip.py` maps CUSIPs to tickers
  (OpenFIGI, cached), `watchlist.py` compares two quarters, `sync.py` runs it all and is the CLI.
- **Data fixes:** filers still reporting in thousands (found against the median price over all filers), repeated rows,
  amendments counted only from their own date, share splits (the same jump at most holders), changed security codes,
  notices ("reported by another manager") and missing filings, which are never shown as sales.
- **Tools:** `holdings_13f` (reads) and `holdings_13f_sync` (asks first). **Viewer:** "13F watchlist" in the Factors tab.
- **`firms.toml`** in the data folder is the user's own list and never belongs in this repo.
- **Frozen log:** `--freeze` saves a quarter's watchlist once, after the deadline, for a later honest test.

**Verified:** 50 tests (12 new, offline, made-up firms). On real data: 9 quarterly files (2024-09-30 to 2026-09-30); four
firms' positions, purchases and sales equal to 13f.info's, except convertible bonds (not stock here) and one reverse
split with a new code, which 13f.info shows as a sale plus a purchase; five filings identical through both routes.

**Not done:** no backtest, so nothing here says the list makes money.

## 2026-12-25 — 0.10.1: factor_strategy checks every variant first (SOPHIE 0.28.17)

- `factor_strategy` create and in_sample pass `check` (SOPHIE's `runner.check_spec`): a bad variant stops before
  the strategy is written or any variant runs (the same fix as option_study's; the kit is shared).
- Verified: 38 tests against SOPHIE 0.28.17.

## 2026-12-25 — 0.10.0: external factors (Fama-French, AQR, JKP) as a dataset; attribution; factor-set risk models

**What changed**
- **`us_factors` dataset** (`external.py`, tool `factor_data_sync`, CLI `python -m sophie_factor_research.external`):
  the free files already in D:\sophie-data\external_factors become one daily Parquet (decimal returns, 22 columns:
  mkt_rf smb hml rmw cma rf mom from Ken French to 2026-10-30; qmj bab from AQR's USA column to 2026-09/10; 13
  jkp_* themes to 2025-12-31), registered as a `series` dataset with a manifest of each column's span. No network.
- **Factor sets** (`factors.py:FACTOR_SETS`): capm, ff3, ff5_mom, aqr, jkp_themes.
- **Attribution** (`ls/worker/attribution.py`): every qlib_ls backtest with the dataset regresses its daily return on
  each set in `attribution` (default capm + ff5_mom), whole run and out of sample, Newey-West t (5 lags); notes
  name the alpha and the largest loadings; a warning when the market-only alpha (t >= 2) vanishes after the
  larger set. engine VERSION 7.
- **Factor sets as risk models:** `optimizer.risk_model` = any set (time-series betas over `lookback`, B F B' + D;
  falls back to the sample model, labelled, with under 60 days of factor data).

**Results**
- ep-books (run 180b1aaff51b, the holdout spec): alpha out of sample 6.2% (t 2.8) vs the market, 5.8% (t 2.7) after
  ff5_mom, 5.9% (t 2.7) after aqr, 4.7% (t 2.4) after jkp_themes (to 2025); loadings rmw +0.13 (t 7.5), smb +0.09,
  hml +0.05, mom -0.05; JKP value +0.73 (t 11). The edge is not just known factors.
- Risk models, ep optimizer 2011-2020 in sample: bias ff5_mom 1.28 (run 5e3bde73e81b), jkp_themes 1.23
  (5ce6f75ed952), toraniko 1.43, sample 1.07-1.12. Every factor model under-forecasts on optimized books.

**Verified:** 38 tests (new: Ken French parsing, attribution recovers planted betas and alpha, the factor-set risk
model and its fallback, spec checks); dataset built and registered (10 s); the three live runs above.

## 2026-12-25 — 0.9.0: risk models for the optimizer (toraniko) and the bias check

**What changed**
- **Risk-model registry** (`ls/worker/riskmodel.py:RISK_MODELS`), chosen with `optimizer.risk_model`: `sample` (the
  in-house model, default, same variance as before) and `toraniko`, a Barra-style factor model from
  [toraniko](https://github.com/0xfdf/toraniko) 1.1.1: each day, returns regressed on market + sector + style
  exposures (sqrt market-value weights, sectors summing to the market, styles orthogonalized to them); styles are
  the folder's EXPOSURE_FACTORS, winsorized 5% and z-scored daily; covariance B F B' + D over `lookback` days.
- **The check:** every optimizer run reports `risk_check` = the bias statistic per model (std of the held book's
  window return over its forecast volatility; 95% band 1 ± sqrt(2/n)); a model outside the band warns. A toraniko run
  also grades the sample model on its books. engine VERSION 6.
- **toraniko 1.1.1's own loop fails on our panel** (`estimate_factor_returns` builds residuals from per-day dicts:
  polars "extra key in dict" when the stocks change from day to day), so the day loop is ours and calls its
  estimator `toraniko.model._factor_returns`. It pins numpy ~=1.26 but runs on numpy 2: installed in qlib's env
  with `--no-deps` (+ polars); the dev group has it under a `[tool.uv] override-dependencies` numpy>=1.26.

**First result** (ep, sector-demeaned, optimizer, sp500_qlib 2011-2020, in sample only; runs db87920d7572 sample,
e3c6ed5fbb23 toraniko): sample model bias 1.12 (band 0.87-1.13), vol 4.5%, ~141 names, Sharpe -0.16; toraniko
bias 1.43 (under-forecasts), its books vol 5.5%, ~122 names, Sharpe -0.36, max drawdown -26%; the sample model graded
on toraniko's books: 1.08. Default stays `sample`. Ideas: exponential weighting (half-life), a specific-risk floor,
industry rather than sector granularity.

**Verified:** 34 tests (new: the sample risk equals the old variance; toraniko recovers a planted factor structure and
drives the optimizer; the bias statistic is ~1 when calibrated; spec checks); two live runs above (toraniko 27 s).

## 2026-12-25 — 0.8.0: other markets (a China A-share example); reports rank the backtest's universe

**What changed**
- **Any qlib folder:** a strategy on a dataset other than the panel's (`strategy.on_panel`) gets its own Data text
  (`OTHER_DATA` + the dataset's description) in the record and the Factors tab, never the S&P panel's manifest. A
  folder without `$sector` (`ls.engine.has_sectors`) turns the `has_sector` filter off and refuses sector
  neutralizing, sector-neutral quantiles and the optimizer. backtest_guide has an "Other markets" part (China:
  csi300 / SH000300, `$volume` in lots so `min_dollar_vol` 500000 = 50 million yuan, costs, no single-stock shorts).
- **Memory:** the worker loads only the market's members in the period and the benchmark (it loaded every
  instrument: 6,183 in the China folder, which ran the machine out of memory). Same stocks on the panel: US
  results unchanged.
- **Fixed: reports ranked another universe.** `factor_report` and `in_sample`'s report did not pass the strategy's
  filters (or neutralize), so they used the defaults; on the panel those matched the specs used so far, but on the
  China folder (other units) about 6 stocks passed and the ICs were noise (0.27-0.30). Both pass them now, the tool
  takes `benchmark`, `filters` and `neutralize`, and a report with under 30 stocks per date warns.
- **The China example** (project `cn-factor-ls`, dataset `cn_qlib` = chenditc/investment_data release 2026-12-21 in
  D:\sophie-data\qlib\cn_qlib): SOPHIE ran `csi300-price` by the protocol. In-sample report (7109634631e9,
  2010-2020, ~185 stocks a date): lowvol_60 IC 0.063 t 2.7, max_21 0.046 t 2.2, mom_12_1 0.047 t 2.1, rev_1m 0.032
  t 1.5, illiq_21 and dollar_vol ~0. Holdout (rev_1m + lowvol_60 + max_21, run 082df7e24312): rank IC 0.071 t 4.2
  but beta -0.45 to SH000300, turnover 2.45, out-of-sample CAGR -5.5%, Sharpe -0.13, max drawdown -69%: rejected.
  Her factor choice came from the broken report (rev_1m would not have passed); the record's changelog says so.
- Skill: pass the strategy's market/benchmark/filters to `factor_report`; a section on other markets.

**Verified:** 30 tests (new: a folder without sectors; a strategy on another dataset); worker load on csi300
2010-2026 0.38 GB, 33 s; the Factors tab shows the China strategy's own data, no page errors.

## 2026-12-25 — 0.7.0: exposures, the selection's Deflated Sharpe, optimizer defaults, the protocol skill, one-command refresh

**What changed**
- **What the book bets on:** every backtest measures its exposure to six style factors (`EXPOSURE_FACTORS`: size,
  momentum, volatility, reversal, ep, bm, those the folder has fields for): the long basket's mean rank minus the
  short basket's, -1..1, per rebalance (`exposures.csv`), whole run and out of sample. A warning names the largest
  one when it is not among the strategy's own factors. Shown in the record's Portfolio section and the tab.
- **The selection's Deflated Sharpe** (`strategy.selection`): at the holdout, the chosen variant's in-sample DSR over
  the number of trials (variants + walk-forward settings) and their Sharpe dispersion, in the holdout reply, the
  record and the Backtest panel. Under 0.95 the in-sample pick is within the luck of choosing.
- **Optimizer defaults:** risk_aversion 200 (was 10), from a sweep judged on diversification and how often the beta
  limit binds (not on Sharpe: the sweep spans holdout years): ~150 names, vol 5.0%, beta binding 6% of months.
- **`skills/factor-ls-protocol/SKILL.md`**, the fixed order and what to report; copied into the `us-factor-ls`
  project; the prompt tells SOPHIE to follow it.
- **One-command refresh:** `python -m sophie_factor_research.panel` (and `equity_panel_sync`) also rebuild sp500_qlib.
- **Live checks run from this repo's environment** (AGENTS.md rule 5): other sessions' syncs in sophie-code put the
  locked plugin back over the editable one three times.
- Fixed: a `//` comment pasted into the middle of a line in 0.6.0 hid `const ic` and broke the whole Factors tab; a
  test now refuses code after a line comment in the page script (it flags the 0.6.0 line).
- Engine version 5.

**Verified**
- 28 tests (27 here + the tab-script rule; lightgbm and cvxpy run in this repo's env; CI green).
- **End to end through SOPHIE** (`ep-books`: ep alone, quantile vs optimizer, sector-demeaned): she followed the skill,
  chose the optimizer from in-sample drawdown and turnover, read the exposures (ep +0.72, bm +0.26: no hidden bet), the
  selection's DSR 0.29, the gate (3/4: IC t 1.81) and called the accepted holdout (OOS Sharpe 1.03, max DD -5.7%) "a
  fragile pass, not a durable edge"; her numbers matched the record. The tab in headless Chrome, no script errors.
- Memory: the run was first stopped by Claude Code when the machine ran low (the local model server holds 16.7 of
  31.7 GB); the qlib worker itself peaks at ~0.5 GB (measured), so nothing in the plugin changed for it.

## 2026-12-24 — CI, and every test runs

- The dev group adds lightgbm, scikit-learn and cvxpy, so the model and optimizer tests run here instead of
  skipping (in production both run in qlib's environment). `.github/workflows/ci.yml`: `uv sync --group dev` and
  `uv run pytest` on Ubuntu and Windows, every push. Verified: 26 passed, 0 skipped.

## 2026-12-24 — 0.6.0: explaining a strategy through NotebookLM (plan step 6; live check pending)

- `explain.py`: `factor_strategy(action="explain")` writes `strategies/<name>/EXPLAIN.md` (the layers' texts, a
  glossary of the numbers, then the full record) as one NotebookLM source and returns the steps with three fixed
  questions (`PROMPTS`: a briefing for a PM, an audio overview, a skeptical risk manager's critique).
  `save_explanation(kind, text)` files NotebookLM's briefing / critique (`notebooklm/<kind>.md`) or the audio file's
  path; the record gains "NotebookLM explanations" (with the briefing), the Factors tab a NotebookLM panel (the
  briefing, the critique, an audio player through the Projects tab's `/projects/file`).
- The Factors strip's factor count now comes from the charted run's own spec (it showed the base spec's).
- Verified offline (26 tests: the source, the steps, every save, the record section, the tab's data). **Live check
  pending:** NotebookLM's Google sign-in expired (token fetch fails; `notebooklm auth refresh` cannot renew it); the
  user runs `notebooklm login`, then SOPHIE runs the flow on value-ep.

## 2026-12-24 — the first accepted strategy: value-ep (a size bet, survivorship-suspect)

- SOPHIE, end to end (`us-factor-ls/value-ep`, 2011-2026, holdout from 2021, sector-neutral): ep alone (Sharpe -0.12
  in-sample) and ep + bm (-0.04) lost; ep + size made Sharpe 0.48 in-sample, chosen on that alone; its one holdout
  passed both kill criteria and all four gate checks: OOS Sharpe 0.79, CAGR 7.5%, max drawdown -13%, beta 0.02, PSR
  0.98. Every number in her summary matched STRATEGY.md; the gate's OOS Sharpe equals the record's (the 0.5.0 fix).
- Her reading, and ours: the book is a sector-neutral **size** bet (inside it ep's rank IC 0.003, size 0.038), not
  value. Size is what survivors-only prices flatter most (the small members that failed are missing), so this is
  not evidence of an edge until it is retested on prices that include delisted stocks (plan §9).

## 2026-12-24 — 0.5.1: the EDGAR pass on real filings; a period-end typo rule; a versioned cache

**What changed**
- `edgar.py` rule 0: a period end after its own filing date (a filer's cover-page typo: AAL dated shares 2027-07-17
  in a 2026 10-Q) is capped at the filing date. Without it, rule 5 took the typo as the newest period and dropped
  every later real filing (AAL's share count froze).
- The EDGAR row cache is keyed by `edgar.EXTRACT_VERSION` (`equity_panel_sync/edgar/v2/`), so changing a rule
  re-extracts every company instead of reusing rows made under the old rules.

**Verified (real data; SEC_USER_AGENT set by the user)**
- 141,314 point-in-time rows for 627 companies: assets 627, equity 626, net_income 623, cfo 617, revenue 609,
  shares 599, gross_profit 293 (many firms do not tag it). XBRL starts in 2009.
- No field's period steps back; nothing is usable before its period ends (35 typo rows before the fix, 0 after);
  usable a median 36 days after the period ends (95% within 60); Apple's assets match its 10-K (FY2024 $365.0B,
  usable the day after filing).
- sp500_qlib rebuilt with `$assets $cfo $equity $gross_profit $net_income $revenue $shares`.
- First fundamental factor report, 2011-2026 (`38c810b08243`): ep rank IC 0.021 (t 2.26) and size 0.034 (t 4.62) clear
  the bar; bm, roe, gp_a, asset_growth, accruals do not; mom_12_1 and lowvol_60 stay negative. Size is the factor
  survivorship flatters most (the small members that failed are missing): treat it as suspect until tested with
  delisted stocks.

## 2026-12-24 — 0.5.0: models, filters, neutralization, the optimizer, the pass gate (plan step 5)

**What changed**
- Layer 3, `ls/worker/filters.py`: `FILTERS` (min_price $5 raw, min_dollar_vol $20M over 20 days, min_history 252
  days, has_sector), on by default, each overridable or off; each filter's mean exclusions per rebalance reported.
- Layer 2: `neutralize: "sector"` (ranks demeaned within sector); models `composite`, `ic_weighted` (trailing mean
  rank IC of finished windows only; equal weights until 12 are done) and `lgbm` (`ls/worker/models.py`: LightGBM
  retrained each year on the `train_years` before it, labels overlapping the test year purged; no score before the
  first training window). Ranks are now computed on signal dates only (fast).
- Layer 4: `quantile_weights` (optionally `sector_neutral`), and `builder: "optimizer"` (`ls/worker/optimizer.py`,
  cvxpy/CLARABEL): z-scored score minus risk aversion x annual variance (sample covariance shrunk halfway to the
  diagonal) minus a turnover penalty; sum w = 0, gross <= 2, |w| <= 2%, |beta| <= 0.05, each sector's net <= 5%;
  falls back to quantile weights when a solve fails; reports solves, fallbacks and how often each limit binds.
- Layer 5: one weights-based simulation for every builder; the pass gate (rank IC t > 2, OOS Sharpe > 0.5, OOS
  |beta| < 0.2, >= 3 OOS years), its OOS Sharpe re-scored with SOPHIE's own split so it matches the record.
- `factor_strategy` gains `walk_forward` (a grid, the core's `quant/walkforward.py`) and `grid` at create. The record
  and the Factors tab show the model, filters and exclusions, the optimizer, the walk-forward windows and the gate.
- Engine version 3 (filters on by default change results).

**Verified**
- 23 offline tests (+ the LightGBM checks run as a script in qlib's environment: no score before training, purged
  windows, IC 0.74 on a synthetic signal).
- Real data, 2006-2026: composite sector-neutral 29 s, ic_weighted 22 s, lgbm 38 s, optimizer 129 s (251 solves, 2
  fallbacks, beta -0.04); about 328 eligible stocks per rebalance (has_sector removes ~47 former members).
- **End to end through SOPHIE**: `price-ml` (composite vs ic_weighted vs lgbm, sector-neutral), in-sample + factor
  report, walk-forward on the composite (5 windows, winners not stable), one holdout (composite): REJECTED (OOS
  CAGR -5.7%, Sharpe -0.48); her summary matched the record. Found: the gate's OOS Sharpe (-0.37, the worker's own
  estimate) differed from the record's (-0.48): fixed by `rescore_gate`.

**Next**
- The EDGAR pass (SEC_USER_AGENT is set) -> rebuild sp500_qlib with the fundamentals -> fundamental factor report
  and a value + quality strategy. Then plan step 6 (NotebookLM) and 7 (paper trading).

## 2026-12-24 — 0.4.0: on SOPHIE's plugin kit (sophie-code 0.28.0, PLUGIN_API 1)

- `plugin.py`: `require_api(1, ...)`, `needs("duckdb")` instead of an import guard; the plugin's name is `factor`
  (its entry point's name). The manifest and STRATEGY.md go through `core.files.atomic_write`. The Factors tab uses
  the shared header (`shared_header=True`) and the core's `mdRender`; its own nav and Markdown renderer are gone.
  The dev group pins `sophie-code[quant]>=0.28.0`.
- Verified: 16 tests in this repo's environment and in SOPHIE's; the tab in headless Chrome (record, Model
  layer); SOPHIE (`-n`) lists the rejected `rev-lowvol` strategy and points to its record and the Factors tab.

## 2026-12-24 — 0.3.0: the strategy record and the Factors tab (plan step 4)

**What changed**
- `strategy.py`: a factor strategy is SOPHIE's shared study record (`sophie_code.quant.study`, moved into the core
  from the option plugin so both use one lifecycle), `KIND = "factor"`. `LAYERS`: one plain-English text per layer,
  used by the record, the tool replies and the tab. `render` writes STRATEGY.md from strategy.json, the stored runs,
  the panel manifest and the in-sample factor report; every number with its run id.
- `factor_strategy` tool: list, create (base spec must be qlib_ls; kill criteria compare with values), in_sample
  (every variant plus a factor report on the same dates), holdout (once), report.
- `viewer.py`: the Factors tab (`sophie_code.viewer_tabs`): strategies of every project; a strip of seven layers
  with a status light and one number each; a panel per layer with its text, numbers and charts (cleaning; factor
  table and IC bars; IC by year; eligible stocks; quintiles and turnover; the book's equity and the baskets vs SPY
  with the holdout shaded, kill criteria, every warning); the record; `?layer=` links to one layer.

**Verified**
- 16 offline tests (the tool's stages with the runner and report faked, the record's sections, the tab's API).
- **End to end through SOPHIE** (`python -m sophie_code -n ... --project "us factor ls"`, local model): she created
  `rev-lowvol` (rev vs rev + lowvol), ran in-sample with a factor report, chose `rev` from in-sample numbers only,
  ran the holdout once, and reported REJECTED (OOS CAGR -4.1%, Sharpe -0.12, max drawdown -47.4%; both kill
  criteria failed) with the caveats; every number matched STRATEGY.md and the stored runs.
- The Factors tab in headless Chrome on that strategy: Data, Factors, Model, Portfolio and Backtest panels and the
  record render with real numbers.
- Found on the way: (1) SOPHIE first filed the strategy with `option_study` (it accepted any engine): fixed in
  sophie-option-research 0.1.2 and in this prompt; (2) `uv run` in sophie-code re-installs the locked plugin over an
  editable one when the core's version changes, so live checks run SOPHIE with `.venv/Scripts/python -m
  sophie_code`; (3) `python -m sophie_code.extensions.viewer` serves no plugin tabs (the module loads twice and the
  isinstance check fails), reported to the core.

**Next**
- 0.4.0: move onto SOPHIE's plugin kit (v0.28.0): `needs()`, `atomic_write`, the shared tab header and `mdRender`,
  plugin name `factor`, a minimum SOPHIE version.
- SEC_USER_AGENT (the user) -> EDGAR pass -> fundamental factors. Then plan step 5.

## 2026-12-24 — 0.2.1: installed by SOPHIE as her `factor` extra

- SOPHIE installs this repo from GitHub as a git source in her lock file (like sophie-paper-research), so a full
  `uv sync` no longer removes it. This repo has its own dev environment (SOPHIE from GitHub, `uv run pytest`).
- Verified: `uv run pytest` here (13 passed); in sophie-code, `uv sync --all-extras` installs it and SOPHIE lists
  the `factor` plugin and the `qlib_ls` engine.

## 2026-12-24 — 0.2.0: the qlib_ls engine and factor reports (plan step 3)

**What changed**
- `ls/`: engine `qlib_ls` (entry point `sophie_code.quant_engines`, runs in qlib's environment): factor registry
  (6 price factors, 7 fundamental ones), clip + rank per day, equal-weight composite, point-in-time membership as
  the filter, dollar-neutral quantile portfolio, vectorized backtest with drift, costs and borrow. Metrics: rank
  IC (mean, t, hit, IR), Q1..Q5, legs, beta, turnover, cost and borrow drag, each factor's IC; warnings for
  beta, weak IC, survivorship.
- `factor_report` tool: per factor and the composite, rank IC and its t, IC at 1/5/21/63 days, Q5-Q1, rank
  stability, IC by year, factor correlations; cached by job hash.
- The math is pandas/numpy only (`lsmath.py`), so it is tested offline; the worker only adds qlib loading.

**Verified**
- 13 offline tests (ranking, composite, timing, a real signal earned and a common shock hedged, costs, eligibility,
  IC/quintiles/stability/correlation, the worker's outputs with qlib swapped out, spec checks).
- Timing: a deliberate look-ahead factor (next month's return) gets rank IC 0.97 with ordered quintiles on the
  real panel, so research and backtest measure the window the portfolio earns.
- Real data: factor report on sp500_qlib 2006-2026 in 53 s; every price factor's rank IC is within 0.01 of 0.
- **End to end through SOPHIE** (`sophie -n`, local model): she ran the factor report, picked rev_1m + illiq_21,
  backtested qlib_ls with oos_start 2020 (run 0ce615659fd3), reported rank IC 0.008 (t 0.70), non-monotonic
  quintiles, legs, beta 0.26, CAGR 0.8% after costs, out-of-sample -32%, all five warnings, and concluded "no
  edge". Every number matched the stored run. One slip, the short leg's meaning, fixed in the guide and notes.

**Next**
- SEC_USER_AGENT (the user) -> EDGAR pass -> value / quality / investment factors.
- Plan step 4: the strategy record (STRATEGY.md) and the viewer's Strategy page.

## 2026-12-24 — 0.1.0: the repo, and layer 1 (the equity panel)

**What changed**
- Started as `plugins/sophie-factor-research` in sophie-code, then made its own repo (the user's call): the
  factor work is a domain of its own and needs SOPHIE's quant tools in the same environment.
- `panel/`: the point-in-time S&P 500 equity panel (plan step 2), moved here from sophie-pipeline, whose numpy
  1.x environment cannot hold SOPHIE's quant tools: membership periods (fja05680/sp500; Wikipedia dropped its
  changes table), GICS sectors (Wikipedia), adjusted prices since 2005 (yfinance), SEC EDGAR fundamentals by
  filing date, named cleaning checks including reused tickers, atomic publish under SOPHIE_QUANT_DATA with a
  manifest that is also the datasets' status file; registered as sp500_bars / sp500_fund / sp500_membership.
- `plugin.py`: `equity_panel_status`, `equity_panel_sync` (asks first), a prompt section; CLI
  `python -m sophie_factor_research.panel`.

**Verified**
- Offline tests (EDGAR rules, every cleaning check, the whole sync with fake sources, the tools' replies,
  registration) pass in SOPHIE's environment.
- Real build without fundamentals: 1,043 members since 2005, 636 with clean prices (3.1 M rows, 2005-01-03 to
  2026-12-24), 408 without prices (delisted), 74 reused tickers dropped; qlib 0.9.7 reads the built
  `sp500_qlib` folder and sees 255 members in 2006, 432 in 2020, 503 today.
- SOPHIE built `sp500_qlib` from the panel herself and described its contents and limits correctly (one slip,
  `factor`, fixed in the dataset description).

**Next**
- The user sets SEC_USER_AGENT in SOPHIE's .env; then a full `equity_panel_sync` with fundamentals and a
  rebuild of `sp500_qlib`.
- Plan step 3: the `qlib_ls` engine (factors, composite, quintile dollar-neutral, vectorized backtest) and
  `factor_report`.
