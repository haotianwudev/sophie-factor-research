"""SOPHIE plugin entry point (`sophie_code.plugins` group): the factor research tools. Off when SOPHIE's quant
extra is missing (the panel registers datasets through sophie_code.quant)."""

from __future__ import annotations

from sophie_factor_research.panel import paths
from sophie_factor_research.panel.sources import SourceError
from sophie_factor_research.panel.sync import format_status, last_status, register_with_sophie, sync_equity_panel

PROMPT = """## Factor research (S&P 500 equity panel, qlib_ls)
Order for a factor long/short study: `equity_panel_status` -> `factor_report` (single factors: is each real?) -> `backtest_guide("qlib_ls")` -> `backtest` with engine qlib_ls and an oos_start -> report rank IC, quintiles, legs, beta, then return after costs, with every warning.
Factor and long/short stock research reads the equity panel: datasets sp500_bars, sp500_fund, sp500_membership, and the qlib folder sp500_qlib built from them. Call `equity_panel_status` before such work; `equity_panel_sync` rebuilds the panel. Its prices are survivors only (no delisted stocks): say so with every result. EDGAR fundamentals need SEC_USER_AGENT in .env: a contact only the user gives (config_set); never guess one."""

ASK_BEFORE = ["equity_panel_sync"]

# shared by both tools and the CLI: how the panel becomes something the qlib engines read
NEXT_QLIB = ('Next: quant_setup("build_qlib_data", dataset="sp500_bars", fundamentals="sp500_fund", '
             'membership="sp500_membership", name="sp500_qlib", overwrite=True) builds the qlib folder (market '
             '"sp500" = point-in-time members, $sector, each fundamental as $<field>).')


def make_tools(home) -> list:
    """home: SOPHIE's QuantHome (its data_dir holds the panel)."""
    from langchain_core.tools import tool

    panel, sync_dir = paths(home.data_dir)

    @tool
    def equity_panel_status() -> str:
        """What the S&P 500 equity panel holds (prices, membership, sectors, EDGAR fundamentals), when it was built,
        what cleaning dropped or flagged, and what is missing. Read-only, no network."""
        m = last_status(sync_dir)
        return format_status(m) + ("\nNext: equity_panel_sync to build it." if not m else "\n" + NEXT_QLIB)

    @tool
    def equity_panel_sync(limit: int = 0, fundamentals: bool = True) -> str:
        """Rebuild the S&P 500 equity panel from free sources: membership history (fja05680/sp500), GICS sectors
        (Wikipedia), adjusted daily prices since 2005 (yfinance), point-in-time fundamentals (SEC EDGAR, by filing
        date; needs SEC_USER_AGENT in SOPHIE's .env, set by the user). Cleans, publishes atomically, registers the
        datasets sp500_bars / sp500_fund / sp500_membership. limit=N: a trial on the first N of today's members.
        fundamentals=False: skip EDGAR. About 1 minute without fundamentals; the first EDGAR pass takes longer."""
        try:
            m = sync_equity_panel(limit=limit or None, fundamentals=fundamentals, log=lambda *_: None,
                                  panel=panel, sync_dir=sync_dir)
        except SourceError as exc:
            return (f"Failed: {exc}\nNext: tell the user; SEC access needs SEC_USER_AGENT, which they set "
                    "themselves; or sync again with fundamentals=False.")
        names = register_with_sophie(home, panel, sync_dir)
        return f"{format_status(m)}\nRegistered datasets: {', '.join(names)}.\n{NEXT_QLIB}"

    @tool
    def factor_report(factors: list[str] | None = None, data: str = "sp500_qlib", start: str = "2006-01-01",
                      end: str = "", rebalance: str = "M", market: str = "sp500", force: bool = False) -> str:
        """Single-factor research before a backtest: for each factor (and their equal-weight composite) the rank IC
        with the next period's return, its t-stat and hit rate, IC at 1/5/21/63 days (decay), the top-minus-bottom
        quintile return, rank stability, and the most correlated pairs. factors: names from the registry (omit to
        list them all, with what each captures). data: a qlib folder dataset. Takes about a minute; the same
        question is answered from disk (force=True reruns)."""
        from sophie_code.quant import datasets

        from sophie_factor_research.ls.report import format_report, run_report
        from sophie_factor_research.ls.worker.factors import FACTORS

        if not factors:
            rows = [f"- `{n}` ({'+' if f['sign'] > 0 else '-'}): {f['about']}; needs {', '.join(f['needs'])}"
                    for n, f in FACTORS.items()]
            return "Factors (sign: which end is expected to do better):\n" + "\n".join(rows) + \
                "\nNext: factor_report(factors=[...]) with the ones the data has (fundamentals need the EDGAR pass)."
        try:
            ds = datasets.get(home, data.strip().lower())
            last = end or _last_day(ds.path)
            _, rep = run_report(home, ds, {"factors": factors, "rebalance": rebalance, "market": market}, start, last,
                                force=force)
        except (ValueError, KeyError, datasets.DatasetError) as exc:
            return f"Error: {exc}"
        except RuntimeError as exc:
            return f"Failed: {exc}"
        return format_report(rep)

    return [equity_panel_status, equity_panel_sync, factor_report]


def _last_day(qlib_root: str) -> str:
    from pathlib import Path

    days = (Path(qlib_root) / "calendars" / "day.txt").read_text().split()
    return days[-1] if days else ""


def load(ctx):
    from sophie_code.quant.home import QuantHome

    try:
        import duckdb  # noqa: F401 - the quant extra; the registry reads Parquet through it
    except ImportError:
        return None
    from sophie_code.extensions.plugins import Plugin

    home = QuantHome.from_settings(ctx.settings)
    return Plugin(name="factor-research", tools=make_tools(home), ask_before=list(ASK_BEFORE), prompt=PROMPT)
