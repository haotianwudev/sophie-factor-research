# sophie-factor-research

Factor long/short research for [SOPHIE](https://github.com/haotianwudev/sophie-code), end to end:
point-in-time equity data, factors and models, filters, portfolio construction, backtests on qlib, and paper
trading. A proof of concept: free sources and the simplest working choice at each step, every limit stated.
The plan is [docs/PLAN.md](docs/PLAN.md); where work stopped is [docs/PROGRESS.md](docs/PROGRESS.md).

A standalone package that plugs into SOPHIE, the way sophie-paper-research does: SOPHIE installs it as her
`factor` extra from this repo (a git source in her lock file), and finds it through the `sophie_code.plugins`
and `sophie_code.quant_engines` entry points. It imports SOPHIE's modules but does not declare sophie-code as a
dependency (that would be a cycle); SOPHIE is in this repo's dev group.

## Install into SOPHIE

Nothing to do: `uv sync --all-extras` in sophie-code (and SOPHIE's launcher) installs it. After pushing a
change here, `uv lock --upgrade-package sophie-factor-research` in sophie-code picks it up. To try uncommitted
changes in SOPHIE first: `uv pip install -e F:\workspace\sophie-factor-research --python
F:\workspace\sophie-code\.venv` (the next full `uv sync` puts the locked version back).

Settings live in SOPHIE's `.env` (`SOPHIE_HOME/.env`): `SOPHIE_QUANT_DATA` (where the panel goes) and
`SEC_USER_AGENT` (a contact SEC EDGAR requires, `'<name> <email>'`; you set it, SOPHIE never guesses one).

## Development

Tests run offline in this repo's own environment, with SOPHIE from GitHub, LightGBM and cvxpy in the dev group (CI runs
them on every push, Ubuntu and Windows):

```
uv run pytest
```

Live checks (SOPHIE using this working tree, safe from other sessions' syncs in sophie-code):

```
uv run --project F:\workspace\sophie-factor-research python -m sophie_code -n "<task>" --project "us factor ls" -q
```

Changes follow sophie-code's rules (its `docs/DESIGN.md` §0): every tool reply says what comes next, SOPHIE's
wiki page about this plugin is kept current, tests never touch the network, commit only on a green suite.

| Layer | Subpackage | State |
|---|---|---|
| 1 Data and cleaning | `panel` | built (0.1.0) |
| 2 Factors and model, 3 filter, 4 portfolio, 5 backtest | `ls` (the `qlib_ls` engine, `factor_report`) | first version (0.2.0): registry factors, equal-weight composite, membership filter, quantile dollar-neutral, costs and borrow |
| 2-5 more: LightGBM walk-forward, IC-weighted composite, liquidity / price / history / sector filters, sector neutralization, the cvxpy optimizer, the pass gate; walk-forward tuning of a strategy | `ls`, `strategy` | built (0.5.0) |
| The strategy record (`STRATEGY.md`) and the viewer's Factors tab | `strategy`, `viewer` | built (0.3.0) |
| 6 Paper trading | | to do |

## Strategies: the record and the Factors tab (`strategy.py`, `viewer.py`)

A **factor strategy** is SOPHIE's shared study record (`sophie_code.quant.study`, the same lifecycle as option
studies) for a `qlib_ls` spec, kept in the open project's `strategies/<name>/`:

1. `factor_strategy(action="create", ...)`: hypothesis, kill criteria (on the holdout's out-of-sample numbers),
   a base spec, variants, a holdout start. Written before anything runs.
2. `in_sample`: every variant to the day before the holdout, plus a factor report on the same dates.
3. `holdout`: ONE variant over the whole period with `oos_start`; scored once, whatever the result; the kill
   criteria decide accepted or rejected.
4. `report`: `STRATEGY.md`, regenerated after every stage from `strategy.json` and the stored runs (every number
   with its run id): summary and verdict, hypothesis, kill criteria, data (the panel's counts and cleaning),
   factors (formulas, in-sample single-factor table), model, filter, portfolio, costs, in-sample results per
   variant, the holdout (whole period, out of sample, each criterion), warnings, paper trading, changelog.

The viewer's **Factors** tab (`sophie_code.viewer_tabs`) lists the factor strategies of every project. One
strategy is a strip of its layers, Data, Factors, Model, Filter, Portfolio, Backtest, Paper, each with a status
light and one number; a layer's panel has its plain-English text (`strategy.LAYERS`, the same text as the record),
its numbers and its charts: cleaning counts; the factor table and IC bars; IC by year; eligible stocks over time;
quintile bars and turnover; equity with the long and short baskets and SPY, the holdout shaded, the kill criteria.
"Record" shows `STRATEGY.md`.

## The A shares tab (`ashares.py`)

The viewer's **A shares** tab (`/ashares`), read-only, from files only:

- **Factor library:** the China factor zoo's set version 1 (26 factors in 7 families): each factor's formula, source, the
  Tushare data it reads and when its value is known (`catalogue.json`, written by sophie-pipeline's `china-factors` job), the
  zoo's result (lead and t from 2007 and from 2017, pass or fail alone; `CN_ZOO_TABLE`, default the quant wiki beside this
  checkout) and the build's coverage; then the Tushare data beside it (days on disk) and Tushare's 74 chart indicators as
  one grouped list (computable from `daily` x `adj_factor`, so not downloaded).
- **Stock:** any A share by code or name: Shenwan sector, listing, CSI 300 / 500 membership, names (ST), its factor values
  and ranks at the newest month end, the mix and family ranks by month, the price (qlib's adjusted close), the cost
  distribution (`cyq_perf`, an estimate, `winner_rate` clamped to 100) and its reports as first published. Factor values
  come from the Tushare build (`cn_factors/zoo_v1_ts`), else the zoo's own (`cn_zoo/final`).

Data: `SOPHIE_QUANT_DATA` (`cn_tushare`, `cn_factors`, `cn_zoo`, `cn_paper/qlib` or `qlib/cn_qlib`).

## The research protocol skill

`skills/factor-ls-protocol/SKILL.md` is the fixed order of a factor study (panel status, factor report on in-sample years,
create with a hypothesis and kill criteria, in-sample, optional walk-forward, one holdout, report, explain) and what
to report each time (legs, beta, exposures, the selection's Deflated Sharpe, the gate, every warning). Copy it into a
SOPHIE project's `skills/` folder (the `us-factor-ls` project has it); the plugin's prompt tells SOPHIE to follow it.

## Layers 2-5: the `qlib_ls` engine and factor reports (`sophie_factor_research.ls`)

SOPHIE's tools: `factor_report(factors=[...])` for single-factor research, then `backtest` with
`"engine": "qlib_ls"` (`backtest_guide("qlib_ls")` has every parameter and an example). The engine registers
through the `sophie_code.quant_engines` entry point and runs out of process in qlib's environment, as SOPHIE's
`qlib` engine does.

```
Any qlib folder registered as a dataset works, not only the panel's: `cn_qlib` (China A-shares, the community build
from chenditc/investment_data, CSI 300/500/800 point-in-time membership, price fields only) is the worked example in
a local project (strategy `csi300-price`). backtest_guide's "Other markets" has its units and caveats.

ls/worker/factors.py   FACTORS: name -> qlib expression, sign (higher = better), fields needed, what it captures
ls/worker/filters.py   FILTERS: name -> qlib expression, comparison, default threshold, fields needed (layer 3)
ls/worker/lsmath.py    pandas/numpy only: clip + rank, sector demeaning, composite, IC-weighted composite, rebalance
                       windows, rank IC, quintiles, rank stability, factor correlation, quantile weights (optionally
                       sector-neutral), the weights-based simulation, the pass gate
ls/worker/models.py    LightGBM retrained year by year on the years before (labels overlapping the test year purged)
ls/worker/optimizer.py cvxpy: score vs annual variance and turnover; dollar-neutral, gross, per-name, beta, sector limits
ls/worker/attribution.py the book's return on external factor sets (Newey-West t), alpha after known factors
ls/worker/riskmodel.py risk models for the optimizer (sample covariance; toraniko's Barra-style factor model) and the
                       bias statistic that grades them
ls/worker/main.py      runs in qlib's environment: loads the factors and prices with qlib, then lsmath
ls/engine.py           SOPHIE's side: spec checks (factors exist, the folder has their fields), the guide, results
ls/report.py           factor reports, cached under SOPHIE_HOME/quant/factor_reports/<id>/
```

**Timing (the same in research and backtest):** a score is known at the close of the last trading day of the
month (or week); the portfolio trades `lag` (1) trading days later at the close and holds to the next trade with
the positions drifting. Rank IC and quintiles are measured on exactly that trade-to-trade window. Checked with a
deliberate look-ahead factor (next month's return): its rank IC is 0.97 and its quintiles are ordered, so the
windows line up; a real factor's IC is measured on the window the portfolio earns.

**Portfolio and costs:** long the top `quantile` (20%), short the bottom, equal weight, 1x equity each side
(dollar-neutral, gross 2x), or the cvxpy optimizer (risk aversion 200 by default: about 150 names, the beta limit rarely
binding); costs 5 bp per side of every dollar traded, borrow 50 bp a year on the short leg.

**External factors and attribution (`external.py`, `ls/worker/attribution.py`):** `factor_data_sync` (or
`python -m sophie_factor_research.external`) turns the free factor files already on disk (D:\sophie-data\external_factors:
Ken French FF5 + momentum, AQR QMJ/BAB, the 13 JKP themes; no network) into one daily Parquet registered as the
`us_factors` series dataset. Every qlib_ls backtest then regresses its daily return on the factor sets in
`attribution` (default capm and ff5_mom; also ff3, aqr, jkp_themes; `false` = off), whole run and out of sample:
alpha a year with a Newey-West t, R2, each factor's beta, t and contribution. A warning when an alpha against the
market alone disappears against the larger set. ep-books (holdout 2021-2026): alpha 6.2% (t 2.8) against the market,
5.8% (t 2.7) after FF5 + momentum, 4.7% (t 2.4) after the JKP themes; it loads on profitability (rmw t 7.5),
small size and value, and against momentum.

**Risk models (`optimizer.risk_model`):** `sample` (default: a year's sample covariance shrunk halfway to the diagonal)
, a factor set from `us_factors` (`capm`, `ff3`, `ff5_mom`, `aqr`, `jkp_themes`: each stock's
betas to those factor returns over a year, B F B' + D) or `toraniko` (a Barra-style factor model from [toraniko](https://github.com/0xfdf/toraniko): daily market + sector +
style factor returns estimated from the panel's own size, momentum, volatility, reversal, ep and bm; covariance
B F B' + D). Every optimizer run reports `risk_check`, the bias statistic (the std of each month's return over its
forecast volatility: 1 is calibrated, above 1 the model under-forecasts risk); a `toraniko` run grades the sample
model on the same books, so one run compares both. toraniko runs in qlib's environment and is installed there
without its numpy 1.26 pin: `uv pip install --python <SOPHIE_HOME>/quant/envs/qlib/Scripts/python.exe polars` then
`... --no-deps toraniko==1.1.1`. First comparison (ep optimizer, 2011-2020, in sample): the sample model is
calibrated (bias 1.12), every factor model under-forecasts: ff5_mom 1.28, jkp_themes 1.23, toraniko 1.43 (the
optimizer piles into what a factor model calls low risk); default stays `sample`.

**What the book bets on:** every backtest reports its exposures to six style factors (size, momentum, volatility,
reversal, earnings yield, book-to-market, when the folder has their fields): the long basket's mean rank minus the
short basket's, -1..1. A warning names the largest one when it is not among the strategy's own factors.

**How much the choice is worth:** at the holdout, the chosen variant's in-sample Deflated Sharpe, over the number of
variants (and walk-forward settings) tried; under 0.95 the in-sample pick is within the luck of choosing the best.

**First result (2006-2026, survivors-only S&P 500):** the price factors (12-1 momentum, 1-month reversal, 60-day
low volatility, max daily return, Amihud illiquidity, dollar volume) all have rank IC within 0.01 of zero; no
price-only edge in large caps here. With the EDGAR fundamentals (2011-2026), earnings yield (rank IC 0.021, t 2.26) and size (0.034, t 4.62) clear the bar; the first accepted strategy, `value-ep` (ep + size, sector-neutral, OOS Sharpe 0.79 from 2021), is in effect a size bet, which survivors-only data flatters most.

## Form 13F watchlist (`sophie_factor_research.form13f`)

What the investment firms you choose bought, added, cut and sold each quarter, from free SEC data. A reading aid, not a
signal: positions are up to 4.5 months old and short positions are not reported.

1. Set `SEC_USER_AGENT` in SOPHIE's `.env` (the SEC asks for a contact).
2. Create `<SOPHIE_QUANT_DATA>/form13f/firms.toml`:

```toml
[[firm]]
name = "Berkshire Hathaway"
cik = 1067983        # the SEC filer number
group = "patient"    # free text
top = 10             # its largest positions that count as ideas (0 = all)
# former = [123456]  # older filer numbers of the same firm

[tickers]            # for a security OpenFIGI cannot match: CUSIP = ticker
```

3. Run it (the first time downloads nine quarterly files, about 850 MB):

```bash
uv run python -m sophie_factor_research.form13f.sync                # files, new filings, tickers, watchlist
uv run python -m sophie_factor_research.form13f.sync --no-download   # deadline day: newest filings only
uv run python -m sophie_factor_research.form13f.sync --freeze        # also save the quarter for good
```

In SOPHIE: `holdings_13f` and `holdings_13f_sync` (asks first). In the viewer: Factors, "13F watchlist". An
`OPENFIGI_API_KEY` (free) makes the first ticker lookup faster.

Filings are cleaned before use: values still in thousands, repeated rows, amendments (counted only from their own date),
splits, changed security codes, and firms that filed under another number or not at all (never shown as sales).

### Follow the winners (`form13f/follow.py`)

Do filers who beat the market keep beating it? Each quarter every filer is ranked on its past record and the best ones'
largest stocks are copied, after the deadline and after costs. **It failed its rolling test** (Sharpe 0.29 against 0.67 for
SPY, 2019-08 to 2026-12; 0 of 35 settings ahead): about a third of filers win in a year, and winners win again no more
often than losers. Use it to read the evidence, not to trade.

`uv run python -m sophie_factor_research.form13f.follow` (about a minute) or `holdings_13f_follow(rerun=True)` in SOPHIE; in the
viewer: Factors, "13F: who keeps winning". It reads `<SOPHIE_QUANT_DATA>/form13f/follow/`: `levels.parquet`,
`books.parquet`, `market.parquet` (columns in the module's docstring; you make them) and an optional `follow.toml`:

```toml
tops = [0.01, 0.02, 0.05, 0.10, 0.20]   # share of filers to follow
horizons = [4, 8, 12, 20]               # quarters of record
rules = ["lead", "wins"]                # size of the Sharpe lead, or share of one-year stretches won
```

### The paper record (`form13f/paper.py`)

A forward test without money: the day after each filing deadline it writes down the largest stocks of the filers you
chose, then follows them at market prices beside SPY. List random filers as their own group: chosen ones that do not
beat them show no skill. Settings go in `<SOPHIE_QUANT_DATA>/form13f/paper/paper.toml` (private; an example is printed
when it is missing).

`uv run python -m sophie_factor_research.form13f.paper` (safe to run any time; `--preview` shows the newest books and saves
nothing) or `holdings_13f_paper` in SOPHIE. A book is bought at the first close after it was written down, is never
changed, and a missed quarter is never filled in. Funds and partnerships are left out, as are stocks whose ticker cannot be confirmed by price.

## Layer 1: the equity panel (`sophie_factor_research.panel`)

```
<SOPHIE_QUANT_DATA>/equity_panel/            what SOPHIE reads; nothing else lives here
  bars/year=YYYY/data.parquet                date, symbol, open, high, low, close, volume, factor, sector
  fundamentals/fundamentals.parquet          symbol, field, value, available, period_end, form, filed, cik
  membership/membership.parquet              symbol, start, end, index, company
<SOPHIE_QUANT_DATA>/equity_panel_sync/       bookkeeping (outside the panel: SOPHIE fingerprints the panel)
  manifest.json                              sources, counts, every cleaning check's result, file hashes; the
                                             datasets' status file (ok, summary, synced_at)
  edgar/<cik>.parquet                        extracted EDGAR rows per company, refetched after 7 days
```

Registered as datasets `sp500_bars` (role bars), `sp500_fund` (fundamentals) and `sp500_membership`
(membership). `quant_setup("build_qlib_data", dataset="sp500_bars", fundamentals="sp500_fund",
membership="sp500_membership", name="sp500_qlib")` turns them into the qlib folder: market `sp500`
(point-in-time members), `$sector`, each fundamental as `$<field>`.

### Sources
| Data | Source | Notes |
|---|---|---|
| Membership | [fja05680/sp500](https://github.com/fja05680/sp500) "S&P 500 Ticker Intervals.csv" (MIT) | ticker, start, end since 1996, clipped to 2005. Wikipedia's page no longer has its changes table |
| Sector | Wikipedia "List of S&P 500 companies" | today's GICS sector: only today's members have one |
| CIK | SEC `company_tickers.json` | every ticker listed today |
| Prices | yfinance, `auto_adjust=False` | raw OHLC + Adj Close; `factor = adj / raw`, prices x factor, volume / factor (qlib's convention) |
| Fundamentals | SEC EDGAR company facts | needs `SEC_USER_AGENT` (a contact) in SOPHIE's `.env`, set by the user |

### Point-in-time rules for fundamentals (`edgar.py`)
1. Only 10-K / 10-Q and their amendments.
2. Flow fields (`net_income`, `revenue`, `gross_profit`, `cfo`) are annual values (330-400 day durations);
   stock fields (`equity`, `assets`, `shares`) are instants from any 10-K or 10-Q.
3. Fallback tags per field in priority order (revenue changed tag in 2018).
4. Per filing, only its own latest period: the comparatives a filing repeats are dropped.
5. A filing about a period older than one already known is dropped (an old amendment never replaces a newer
   figure); the same period filed again replaces it.
6. `available` = filed + 1 day.

### Cleaning (`clean.py`: each check a named function; counts and examples go into the manifest)
| Check | Action |
|---|---|
| bad_price | drop rows with a price at or below 0, or no close (an unfinished session) |
| duplicate_bar | drop repeats of a symbol and date |
| ohlc_inconsistent | repair high / low to cover open and close |
| spike_reversal | drop a one-day move over +100% or under -50% that reverses 80% the next day |
| stale_price | drop 5+ days of an unchanged close with no volume |
| factor_jump | flag an adjustment factor moving over 50% in a day |
| zero_volume | flag days with no volume |
| reused_ticker | drop every bar of a former member whose prices start after it left (the ticker now belongs to another company: CPWR, CSRA) |
| bad_interval, before_panel | membership ending before it starts; periods before 2005 |
| nonpositive_size, shares_outlier | assets or shares at or below 0; shares moving 20x between filings |

### Running it
```
uv run python -m sophie_factor_research.panel --limit 20   # a trial on 20 of today's members
uv run python -m sophie_factor_research.panel              # everything, then registers the datasets
uv run python -m sophie_factor_research.panel --status
```
In SOPHIE: `equity_panel_status` (read-only) and `equity_panel_sync` (asks first). Every run rebuilds the whole
panel (adjusted prices change when a dividend is paid, so appending would mix adjustments): about a minute for
prices; the first EDGAR pass a few minutes more, then cached for a week.

### Limits (stated with every result)
- **Survivors only:** yfinance has no delisted stocks. Of 1,043 members since 2005, about 400 have no prices:
  qlib sees 255 of the index's ~500 members in 2006, 304 in 2010, 432 in 2020, 503 today. The missing ones
  are the stocks that failed or were acquired, which flatters every backtest, short side most.
- Sectors only for today's members; former members that still trade have none.
- Tickers reused by another company are dropped, not mapped to the right company.
- Annual flow fields only (no trailing twelve months from quarters); EDGAR tags vary by company.
- The fix for the first limit is a paid source with delisted stocks (Sharadar, Norgate): the plan's §9.
