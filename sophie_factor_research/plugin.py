"""SOPHIE plugin entry point (`sophie_code.plugins` group): the factor research tools. Off when SOPHIE's quant
extra is missing (the panel registers datasets through sophie_code.quant)."""

from __future__ import annotations

from sophie_factor_research.panel import paths
from sophie_factor_research.panel.sources import SourceError
from sophie_factor_research.panel.sync import format_status, last_status, register_with_sophie, sync_equity_panel

PROMPT = """## Factor research (S&P 500 equity panel)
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

    return [equity_panel_status, equity_panel_sync]


def load(ctx):
    from sophie_code.quant.home import QuantHome

    try:
        import duckdb  # noqa: F401 - the quant extra; the registry reads Parquet through it
    except ImportError:
        return None
    from sophie_code.extensions.plugins import Plugin

    home = QuantHome.from_settings(ctx.settings)
    return Plugin(name="factor-research", tools=make_tools(home), ask_before=list(ASK_BEFORE), prompt=PROMPT)
