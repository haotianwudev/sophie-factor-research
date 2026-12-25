# Progress (newest first)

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
