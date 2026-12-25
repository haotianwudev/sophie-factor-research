# sophie-factor-research

Factor long/short research for [SOPHIE](https://github.com/haotianwudev/sophie-code), end to end:
point-in-time equity data, factors and models, filters, portfolio construction, backtests on qlib, and paper
trading. A proof of concept: free sources and the simplest working choice at each step, every limit stated.
The plan is [docs/PLAN.md](docs/PLAN.md); where work stopped is [docs/PROGRESS.md](docs/PROGRESS.md).

A standalone package that plugs into SOPHIE: installed into SOPHIE's own environment, found through the
`sophie_code.plugins` entry point. It imports SOPHIE's modules (and needs her `quant` extra) but does not
declare sophie-code as a dependency, because sophie-code is not on PyPI.

## Install into SOPHIE

```
uv pip install -e F:\workspace\sophie-factor-research --python F:\workspace\sophie-code\.venv
```

SOPHIE's launcher (`uv run --all-extras ...`) keeps it installed; a full `uv sync` in sophie-code removes
packages outside its lock file, so run the line above again after one. Check: SOPHIE's `/plugins` (or the
startup banner) lists `factor-research`, and `equity_panel_status` is among her tools.

Settings live in SOPHIE's `.env` (`SOPHIE_HOME/.env`): `SOPHIE_QUANT_DATA` (where the panel goes) and
`SEC_USER_AGENT` (a contact SEC EDGAR requires, `'<name> <email>'`; you set it, SOPHIE never guesses one).

## Development

Tests run offline in SOPHIE's environment (they import `sophie_code`):

```
F:\workspace\sophie-code\.venv\Scripts\python -m pytest -q tests
```

Changes follow sophie-code's rules (its `docs/DESIGN.md` §0): every tool reply says what comes next, SOPHIE's
wiki page about this plugin is kept current, tests never touch the network, commit only on a green suite.

| Layer | Subpackage | State |
|---|---|---|
| 1 Data and cleaning | `panel` | built |
| 2 Factors and models, 3 filters, 4 optimizer, 5 backtest | (the `qlib_ls` engine) | to do |
| 6 Paper trading | | to do |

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
