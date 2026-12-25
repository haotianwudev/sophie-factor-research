# Plan: factor long/short strategies in qlib, end to end (POC)

The plan this repo follows; written in sophie-code (docs/plans/factor-ls.md, now a pointer here).

Status: step 1 (sophie-code v0.25.0), step 2 (0.1.0: the equity panel) and step 3 (0.2.0: the qlib_ls engine, factor reports) and step 4 (0.3.0: the strategy record on SOPHIE's shared study record, the Factors tab) and step 5 (0.5.0: models, filters, neutralization, optimizer, pass gate, walk-forward tuning) done; EDGAR fundamentals wait for SEC_USER_AGENT; steps 6-7 to do. Written 2026-12-24. This is a proof of concept: every step takes the
simplest working choice, but every layer exists end to end, SOPHIE understands every new part, and the user
can follow every strategy in the viewer and through NotebookLM.

## 0. Decisions made

| Question | Decision |
|---|---|
| Price data | yfinance, adjusted daily OHLCV (free). Survivors only: every result is flagged |
| Universe | S&P 500 membership periods from fja05680/sp500 "Ticker Intervals" (MIT; Wikipedia dropped its changes table); today's GICS sector from Wikipedia |
| Fundamentals | SEC EDGAR company facts, keyed by **filing date**; User-Agent contact = the user's email, `SEC_USER_AGENT` in SOPHIE's `.env` (set by the user), never committed |
| Paper trading | Alpaca paper account (free; shorts supported); keys in SOPHIE's `.env` |
| Website | not in the POC (planned only, §9) |
| Strategy write-up | `projects/<slug>/strategies/<name>/STRATEGY.md` in SOPHIE's cache: private, shown in the viewer, in the NotebookLM bundle |
| Rebalance / label | monthly rebalance, 21-day forward excess return label |
| Models | equal-weight z-score composite (baseline) and LightGBM, walk-forward retrained yearly |
| Portfolio | quintile, dollar-neutral and sector-neutral (simple builder) and one cvxpy optimizer (beta-neutral, caps, turnover penalty, shrinkage covariance) |
| Costs | 5 bp per side, 50 bp a year borrow on shorts |

## 1. The six layers and their files

Each layer reads the file the layer before it wrote and writes one file of its own, under the run's folder
`SOPHIE_HOME/quant/runs/<id>/`. Each stage's output is cached by a hash of its inputs, so changing the
optimizer does not retrain the model, and every number can be reproduced from the spec and the data
manifest hash.

```
1 DATA/CLEAN (panel/) -> SOPHIE_QUANT_DATA/equity_panel/ (Parquet; manifest in equity_panel_sync/)
        | quant_setup build_qlib_data
2 ML      factors.parquet, scores.parquet, ic.csv        (qlib worker)
3 FILTER  eligible.parquet (+ reason for each exclusion)
4 OPTIM   weights.parquet  (+ constraint report)
5 BACKTEST report.csv (daily equity, legs, costs), result.json
6 PAPER   paper.sqlite (orders, fills, positions, P&L)    (same code, run daily)
```

## 2. Where each change goes

Decided 2026-12-24: the work is its own **standalone repo and package, `sophie-factor-research`**
(F:\workspace\sophie-factor-research, on GitHub), installed into SOPHIE's environment and found through
entry points, like `sophie-paper-research` but outside sophie-code. Why: the layers are a domain of their own,
and they need SOPHIE's quant tools (numpy 2) in the same process, which sophie-pipeline's environment
(numpy 1.x) cannot give. sophie-code's core keeps only what any engine can use.

### sophie-factor-research (this repo): layers 1-6, the record, the viewer tabs
| Change | Where |
|---|---|
| Layer 1: the equity panel (membership, sectors, prices, EDGAR, cleaning, manifest, register) | `panel/` (**built**) |
| SOPHIE tools `equity_panel_status`, `equity_panel_sync` (asks first); prompt section | `plugin.py` (**built**) |
| Engine `qlib_ls` (an `IsolatedEngine` through the `sophie_code.quant_engines` entry point): checks, guide, stages cached by stage hash | `engine.py` |
| Worker, one module per layer, registries `FACTORS`, `PREPROCESS`, `MODELS`, `FILTERS`, `BUILDERS`, `CONSTRAINTS`, `COST_MODELS` | `workers/ls/{main,factors,filters,optimizer,backtest}.py` (runs in the qlib environment; imports nothing from SOPHIE) |
| `factor_report` tool; metrics for legs, beta, exposures, turnover, capacity, the pass gate | `tools.py`, `metrics.py` |
| Strategy record (§4) and `strategy` tool | `strategy.py` |
| Strategy page and Live tab (`sophie_code.viewer_tabs` entry point) | `viewer.py` |
| Commands `/strategy`, `/paper` (through `run_command` and `tell()`) | `plugin.py` |
| Paper layer: orders, pre-trade checks, kill switch, `paper.sqlite`; brokers {alpaca, dryrun}; keys in SOPHIE's `.env` | `paper/` |
| Tests: offline, synthetic data, qlib mocked | `tests/` |

### sophie-code (core: generic only)
| Change | Where |
|---|---|
| Roles `fundamentals`, `membership`, bars `sector`; point-in-time fields, lenient markets, `$sector` in `build_qlib_data` | `quant/datasets.py`, `quant/qlib_data.py` (**built**, v0.25.0) |
| Anything a plugin needs and the core lacks (an extension point, never a factor special case) | as found |
| SOPHIE's wiki page about the plugin, a DESIGN/MANUAL note on installing it | `docs/` |

### sophie-pipeline
Nothing for now (the equity panel lived there briefly and moved here). Later, optional: the daily scheduled
`equity_panel_sync` + `paper-run` line, and website tables (§9).

### quant-wiki
One page per factor (definition, formula, literature, known decay) and one on the industry long/short
pipeline; the strategy write-up links to them.

## 3. What SOPHIE knows (the agent side)

Following DESIGN §0 rules 3–7: little in the prompt, the details where the work happens.

| Where | What |
|---|---|
| Quant prompt (`quant/plugin.py:PROMPT`) | two lines: cross-sectional long/short strategies use engine `qlib_ls`; read `backtest_guide("qlib_ls")` and follow the project's `factor-ls-protocol` skill |
| `backtest_guide("qlib_ls")` | each layer's params, the factor list, the pass gate, a worked spec |
| Tool docstrings and replies | each reply states the next step (`factor_report` -> "pick factors with rank IC above 0.02, then backtest"; `backtest` -> "write the record with strategy('record')"; `paper` -> "check the Live tab tomorrow") |
| Layer explainers | one short plain-English text per layer in `quant/strategy.py:LAYER_TEXT`, **shared** by the tool replies, the viewer's layer panels and STRATEGY.md (written once) |
| Project skill `factor-ls-protocol` | the fixed order: data status -> factor report -> model -> filter -> optimizer -> backtest walk-forward -> gate -> record -> bundle -> paper; what to report each time |
| SOPHIE's wiki (`docs/sophie-wiki/`) | new pages `quant/factor-ls-pipeline` (overview, the layers), `quant/strategy-record`, `quant/paper-trading`, `viewer/strategy-page`; `quant/quant-research` and `viewer/viewer-overview` updated |
| Command notes | `/strategy` and `/paper` tell SOPHIE what happened and what comes next |

Live check for done: ask SOPHIE "how does the momentum long/short strategy pick its shorts?" and "what does
the filter layer do?" and check she answers from the wiki and the record, not from memory.

## 4. The strategy record (how a strategy is written down)

`projects/<slug>/strategies/<name>/`:
- `strategy.json`: the spec, the run ids per stage, the data manifest hash, the qlib and engine versions. Enough
  to reproduce every number.
- `STRATEGY.md`: regenerated by `strategy("record")` after each run. Sections:
  1. **Summary**: one paragraph, the gate verdict (pass / fail and why), headline numbers after costs.
  2. **Hypothesis**: why the factors should earn a premium (user or SOPHIE writes it; kept across regenerations).
  3. **Data**: sources, universe, dates, cleaning counts, survivorship flag (from `manifest.json`).
  4. **Factors**: name, formula, preprocessing; single-factor IC table and decay.
  5. **Model**: composite or LightGBM, walk-forward windows, top features.
  6. **Filters**: rules and universe size over time.
  7. **Portfolio**: builder, constraints and how often each was binding.
  8. **Costs and execution**.
  9. **Results**: walk-forward out-of-sample table by year, long vs short legs, beta, turnover, capacity,
     drawdowns; in-sample shown only next to it.
  10. **Warnings and caveats**.
  11. **Paper trading**: since date, paper vs backtest, slippage (once live).
  12. **Changelog**: what changed between versions, with run ids.
- The project's `PROGRESS.md` gets an entry per milestone (existing mechanism).
- The record is part of `/project bundle` (`projects/bundle.py`), so NotebookLM gets it.

## 5. How the user follows a strategy

### In the viewer: a Strategy page (Projects tab -> a strategy)
1. **Pipeline strip** across the top: Data -> Factors -> Model -> Filter -> Portfolio -> Backtest -> Paper. Each box
   shows a status light (done / warning / not run) and one key number (stocks, mean rank IC, universe size,
   gross exposure, OOS Sharpe after costs, paper P&L).
2. **Clicking a box** opens that layer's panel: the plain-English explainer (`LAYER_TEXT`), inputs, outputs,
   its chart, its warnings:
   - Data: coverage over time, cleaning counts.
   - Factors: IC table, IC decay, quintile bars, factor correlation heatmap.
   - Model: IC by year, top features.
   - Filter: universe size over time, exclusion reasons.
   - Portfolio: long and short counts, sector net exposure, beta over time, constraints binding.
   - Backtest: equity (long, short, total), drawdown, year table, gate checklist.
   - Paper: paper vs backtest equity, orders, slippage.
3. **Record** button: the rendered STRATEGY.md; **Compare** for two versions side by side.
4. **Live tab** for the paper account across strategies.

### Through NotebookLM
1. `/project bundle` includes each STRATEGY.md and the layer explainers.
2. SOPHIE adds the bundle to the project's notebook and asks for: a **briefing report** ("explain this strategy
   layer by layer to a PM"), an **audio overview**, and a **critique** ("what would a risk manager challenge?").
3. Outputs are copied into the project's NotebookLM cache (existing `nlm_artifacts`) and appear in the viewer;
   the critique's points go into the record's caveats when the user agrees.

## 6. Build order (each a commit on a green suite, docs in the same commit)

| Step | Repo | Result | Live check |
|---|---|---|---|
| 1 | sophie-code | `fundamentals` / `membership` roles, extra qlib fields | build qlib bins from a small synthetic panel |
| 2 | this repo | equity panel: yfinance S&P 500, membership, GICS, EDGAR, cleaning, manifest, plugin tools | `equity_panel_sync` on 20 tickers, then all |
| 3 | this repo | `qlib_ls` stages 2 and 5 (factors, composite, quintile dollar-neutral, vectorized backtest) + `factor_report` | factor report and one backtest on the real panel |
| 4 | this repo | strategy record + Strategy page (strip, Factors and Backtest panels) + wiki pages + skill | SOPHIE explains the strategy; record renders |
| 5 | this repo | filter layer, sector neutralization, LightGBM walk-forward, cvxpy optimizer, gate; remaining panels | walk-forward run passes or fails the gate with reasons |
| 6 | this repo | bundle includes records; NotebookLM briefing / audio / critique flow | real NotebookLM report on the strategy |
| 7 | this repo (+ pipeline scheduler) | paper layer (Alpaca paper), `/paper`, Live tab, daily scheduled run | one paper rebalance; next day's Live tab |

### Live checks run through SOPHIE herself
Each step's live check is done by calling SOPHIE non-interactively, the way the user would ask her, with
this plugin installed in her environment:

```
sophie -n "<task>" --project "us factor ls" -q
```

For example: "sync the equity panel for 20 tickers and tell me what the cleaning dropped", "run a factor report
on mom_12_1, rev_5, lowvol_60, bm", "backtest the composite long/short walk-forward and write the record", "how
does the filter layer decide what can be shorted?". This tests the tools, the replies' next steps and her
understanding at once. Her answers are checked against the stored runs and the record; a wrong or invented
answer is a bug in a tool reply, the guide, the skill or the wiki, fixed there. Anything that asks first
(`equity_panel_sync`, paper orders) runs without `--auto-approve` unless the step says otherwise.

## 7. Done means
- Every number in STRATEGY.md reproduces from `strategy.json` (rerun -> same hash -> same numbers).
- SOPHIE answers questions about the pipeline from her wiki and the record.
- The user can walk the Strategy page layer by layer and has a NotebookLM briefing and audio overview.
- Alpaca paper account trades the strategy daily; the Live tab compares it to the backtest.

## 8. POC limits (said on every result)
Survivors-only prices (yfinance has no delisted stocks); membership rebuilt from Wikipedia's change list;
EDGAR tags vary by company (some fields missing); flat borrow cost; no market impact model beyond bps.

## 9. After the POC
Paid prices with delisted stocks (Sharadar or Norgate); Russell 1000; a style-factor risk model; market
impact; neural models (torch in the qlib env); daily factor returns and paper P&L to Postgres -> GraphQL ->
a page on the Sophie website.
