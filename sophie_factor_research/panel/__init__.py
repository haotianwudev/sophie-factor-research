"""The equity panel (layer 1, data and cleaning): a point-in-time S&P 500 data set for factor research.

    <SOPHIE_QUANT_DATA>/equity_panel/          what SOPHIE reads (registered as datasets; nothing else in here)
        bars/year=YYYY/data.parquet            date, symbol, open, high, low, close, volume, factor, sector
        fundamentals/fundamentals.parquet      symbol, field, value, available, period_end, form, filed, cik
        membership/membership.parquet          symbol, start, end, index, company
    <SOPHIE_QUANT_DATA>/equity_panel_sync/     bookkeeping, never inside the panel (SOPHIE fingerprints it)
        manifest.json                          sources, counts, cleaning results, file hashes; the datasets' status
        edgar/v<N>/<cik>.parquet               extracted EDGAR facts per rules version, refreshed after a week

Modules: sources (every network call, injectable), edgar (company facts -> point-in-time rows),
clean (named checks with counts), sync (build, publish, register, status). Run it with
`python -m sophie_factor_research.panel` or SOPHIE's equity_panel_sync tool.
"""

from __future__ import annotations

from pathlib import Path

START = "2005-01-01"  # the panel's first date: 20 years of history
INDEX = "sp500"
BENCHMARK = "SPY"
DATASETS = {"bars": "sp500_bars", "fundamentals": "sp500_fund", "membership": "sp500_membership"}
QLIB_NAME = "sp500_qlib"
MANIFEST_NAME = "manifest.json"


def paths(data_dir: Path) -> tuple[Path, Path]:
    """(panel, sync_dir) under SOPHIE's big-data folder (QuantHome.data_dir, SOPHIE_QUANT_DATA)."""
    return Path(data_dir) / "equity_panel", Path(data_dir) / "equity_panel_sync"


def norm_symbol(sym: str) -> str:
    """One spelling everywhere: upper case, share classes with '-' (BRK.B, BRK/B -> BRK-B), as yfinance and SEC do."""
    return str(sym).strip().upper().replace(".", "-").replace("/", "-")
