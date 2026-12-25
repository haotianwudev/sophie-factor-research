---
name: factor-ls-protocol
description: "Research rules for factor long/short studies on the S&P 500 equity panel (sophie-factor-research: qlib_ls, factor_report, factor_strategy): the fixed order, what to report, what not to do."
---

# Factor long/short — research protocol

Tools: `equity_panel_status` / `equity_panel_sync`, `factor_report`, `backtest_guide("qlib_ls")`, `factor_strategy`.
Data: `sp500_qlib` (point-in-time S&P 500 members, $sector, EDGAR fundamentals as `$<field>` from 2009; study
fundamental factors from 2011). **Survivors only**: about 400 delisted members have no prices.

## The order (do not skip or reorder)
1. `equity_panel_status`: is the panel current (last date, fundamentals rows)? If stale, ask before `equity_panel_sync`.
2. `factor_report` on the candidate factors, on the in-sample years only (end the day before the planned holdout).
   Pass the strategy's own `market`, `benchmark` and `filters` (else it ranks another universe), and check the
   stocks per date it reports: under 30 the ICs are noise. Keep factors with |rank IC| >= 0.02 and t >= 2; note
   the most correlated pairs.
3. `factor_strategy(action="create")`: write the hypothesis (what should earn a spread and why), kill criteria
   (defaults: sharpe > 0.5, max_drawdown > -0.25), variants, holdout start. Nothing runs before this.
4. `in_sample`; optional `walk_forward` with a small grid (is the choice stable across windows?).
5. Choose ONE variant from in-sample (and walk-forward) numbers only; say why in one sentence.
6. `holdout` once. A second holdout is refused; a new idea is a new strategy.
7. `report`, then `explain` for NotebookLM when the user wants an explanation.

## Always report
- Rank IC and its t-stat, Q1..Q5, both legs (each basket's own return: the book earns long minus short), beta.
- Return after costs, Sharpe, max drawdown, in-sample and out of sample separately.
- **What the book bets on** (`exposures`): if the largest exposure is not one of the strategy's factors, say the
  result may be that bet, not the signal.
- The selection's **Deflated Sharpe** (holdout reply): under 0.95 the in-sample pick may be luck of choosing.
- The pass gate's four checks, and every warning the tools return.

## Another market (e.g. China A-shares, dataset `cn_qlib`)
Skip step 1 (no panel). Read backtest_guide's "Other markets": the market and benchmark names, price factors only,
filters in the folder's own units, higher costs, and whether shorting single stocks is possible there (in China it
mostly is not since 2024: report the long leg against the benchmark as the tradable part).

## Never
- Tune on the holdout years, or rerun the holdout.
- Call a result an edge when it rests on **size** or short-leg gains: survivors-only data flatters both most.
- Invent numbers: every number comes from a tool reply or the record, with its run id.
