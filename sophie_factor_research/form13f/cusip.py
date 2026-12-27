"""CUSIP -> ticker through OpenFIGI, cached. Delisted companies keep a name (no US exchange filter in the request:
with one, OpenFIGI answers "not found" for them); foreign issuers (a CUSIP starting with a letter) are asked as CINS."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import pandas as pd

from ..panel import norm_symbol
from . import sources

COLUMNS = ["cusip", "ticker", "figi_name", "sectype", "listed", "checked"]
US_VENUES = ("UN", "UQ", "UW", "UR", "UA", "UP", "UF", "UV")  # single US venues, for names without the "US" composite
RETRY_DAYS = 90  # ask again about codes that had no answer


def job(cusip: str) -> dict:
    return {"idType": "ID_CINS" if cusip[:1].isalpha() else "ID_CUSIP", "idValue": cusip}


def choose(answer: dict) -> dict:
    """The US listing if there is one, else a US venue's, else no ticker (foreign lines have other symbols)."""
    rows = answer.get("data") or []
    by = {r.get("exchCode"): r for r in reversed(rows)}
    pick = by.get("US") or next((by[v] for v in US_VENUES if v in by), None)
    any_row = pick or (rows[0] if rows else {})
    return {"ticker": norm_symbol(pick["ticker"]) if pick and pick.get("ticker") else "", "figi_name": any_row.get("name") or "",
            "sectype": any_row.get("securityType2") or "", "listed": "US" in by}


def load(root: Path) -> pd.DataFrame:
    p = Path(root) / "cusips.parquet"
    return pd.read_parquet(p) if p.is_file() else pd.DataFrame(columns=COLUMNS)


def update(root: Path, cusips, *, fetch: Callable = sources.fetch_figi, batch: int | None = None, log: Callable = print) -> dict:
    """Ask OpenFIGI about the codes not in the cache. Saves after every request, so a stop loses nothing."""
    cache = load(root)
    now = pd.Timestamp.now().normalize()
    if len(cache):
        stale = cache["ticker"].eq("") & (pd.to_datetime(cache["checked"]) < now - pd.Timedelta(days=RETRY_DAYS))
        cache = cache[~stale]
    todo = sorted(set(cusips) - set(cache["cusip"]))
    batch = batch or sources.figi_batch()
    path = Path(root) / "cusips.parquet"
    for i in range(0, len(todo), batch):
        part = todo[i:i + batch]
        answers = fetch([job(c) for c in part])
        if len(answers) != len(part):
            raise sources.SourceError(f"OpenFIGI answered {len(answers)} of {len(part)} codes")
        new = pd.DataFrame([{"cusip": c, **choose(a), "checked": now} for c, a in zip(part, answers)], columns=COLUMNS)
        cache = pd.concat([cache, new], ignore_index=True) if len(cache) else new
        tmp = path.with_suffix(".tmp")
        cache.to_parquet(tmp, index=False)
        tmp.replace(path)
        log(f"tickers {min(i + batch, len(todo))}/{len(todo)}")
    return {"asked": len(todo), "cached": len(cache)}
