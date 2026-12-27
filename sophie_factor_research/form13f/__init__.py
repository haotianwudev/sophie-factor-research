"""Form 13F: what institutional managers hold, from free SEC data. Independent of the factor code on purpose (only
SOPHIE's settings and `panel.sources` for HTTP), so it can become its own plugin later.

    <SOPHIE_QUANT_DATA>/form13f/
        raw/<file>.zip                 SEC Form 13F Data Sets, as downloaded
        store/<file>_filings.parquet   accession, cik, manager, form, period, filed, amendment, reported_by
        store/<file>_holdings.parquet  accession, cik, period, filed, cusip, kind, shares, value (dollars)
        store/<file>_names.parquet     cusip, name, cls
        store/<file>_prices.parquet    cusip, price (median value / share over all filers), holders
        store/edgar_*.parquet          single filings read from EDGAR before the SEC posts the quarterly file
        cusips.parquet                 CUSIP -> ticker cache (OpenFIGI)
        firms.toml                     the user's own list of firms: stays on this machine, never in a repo
        log/<period>.json              frozen watchlists

Modules: sources (network), store (parse, fix, point in time), cusip (tickers), watchlist (what changed), sync.
"""

from __future__ import annotations

from pathlib import Path

FIRMS_EXAMPLE = '''# The firms whose 13F filings you follow. Private: this file stays on your machine.
# cik: the SEC filer number. former: older filer numbers of the same firm. top: how many of its largest positions
# count as its ideas (0 = all). group and note are free text.

[[firm]]
name = "Berkshire Hathaway"
cik = 1067983
group = "patient"
top = 10

# A security OpenFIGI cannot match can be named by hand: CUSIP = ticker
[tickers]
'''


def folder(data_dir) -> Path:
    return Path(data_dir) / "form13f"


def load_firms(root: Path) -> tuple[list[dict], dict[str, str]]:
    """(firms, hand-made tickers) from firms.toml; ValueError says what is wrong with it."""
    import tomllib

    path = Path(root) / "firms.toml"
    if not path.is_file():
        raise ValueError(f"no firm list yet: {path}. Create it like this:\n{FIRMS_EXAMPLE}")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    firms, seen = [], set()
    for f in data.get("firm", []):
        if not f.get("name") or not isinstance(f.get("cik"), int):
            raise ValueError(f"{path}: every [[firm]] needs a name and a numeric cik, got {f}")
        if f["name"] in seen:
            raise ValueError(f"{path}: {f['name']} is listed twice")
        seen.add(f["name"])
        firms.append({"group": "", "note": "", "former": [], "top": 10, **f})
    if not firms:
        raise ValueError(f"{path} lists no firms")
    return firms, {str(k).upper(): str(v).upper() for k, v in data.get("tickers", {}).items()}
