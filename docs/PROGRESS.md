# Progress (newest first)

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
