"""Bring the 13F store up to date and build the watchlist.

    uv run python -m sophie_factor_research.form13f.sync                 # quarterly files, new filings, tickers, watchlist
    uv run python -m sophie_factor_research.form13f.sync --no-download    # only what is on disk, plus new filings
    uv run python -m sophie_factor_research.form13f.sync --freeze         # also save the quarter's watchlist for good
    uv run python -m sophie_factor_research.form13f.sync --status
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

import pandas as pd

from . import cusip, folder, load_firms, sources, watchlist
from .store import Store

QUARTERS = 9  # two years back, for the patience measure
LATEST = "form13f_watchlist.json"  # in SOPHIE_HOME/quant, where the viewer looks


def _parse(args) -> dict:  # top level: runs in a worker process
    root, path = args
    return Store(root).add_data_set(Path(path))


def read_new_filings(st: Store, cik: int, since=None, *, fetch_submissions: Callable = sources.fetch_submissions,
                     fetch_filing: Callable = sources.fetch_filing, log: Callable = print) -> list[dict]:
    """Store one filer's 13F filings that EDGAR has and the store has not (filed after `since`; default: after the
    oldest one stored)."""
    known = st.read("filings", [("cik", "==", int(cik))])
    seen = set(known["accession"]) if len(known) else set()
    since = pd.Timestamp(since) if since is not None else known["filed"].min() if len(known) else pd.Timestamp("1900-01-01")
    r, out = fetch_submissions(cik)["filings"]["recent"], []
    for acc, form, filed in zip(r["accessionNumber"], r["form"], r["filingDate"]):
        if form.startswith("13F-") and form[4:6] in ("HR", "NT") and acc not in seen and pd.Timestamp(filed) > since:
            log(f"reading {form} of {cik} filed {filed}")
            out.append(st.add_filing(cik, acc, filed, *fetch_filing(cik, acc)))
    return out


def sync(root: Path, *, quarters: int = QUARTERS, download: bool = True, workers: int = 3,
         list_data_sets: Callable = sources.list_data_sets, fetch_zip: Callable = sources.download,
         fetch_submissions: Callable = sources.fetch_submissions, fetch_filing: Callable = sources.fetch_filing,
         fetch_figi: Callable = sources.fetch_figi, log: Callable = print) -> dict:
    """1 download the newest quarterly files, 2 parse the new ones, 3 read followed firms' filings the files do not have
    yet from EDGAR, 4 look up tickers. One firm failing is an error in the result, never a stop."""
    root = Path(root)
    raw = root / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    firms, by_hand = load_firms(root)
    st = Store(root)
    done: dict = {"downloaded": [], "parsed": [], "filings": [], "errors": []}
    if download:
        for url in list_data_sets()[:quarters]:
            target = raw / url.rsplit("/", 1)[1]
            if not target.is_file():
                log(f"downloading {target.name}")
                fetch_zip(url, target)
                done["downloaded"].append(target.name)
    have = set(st.stems())
    todo = [(root, p) for p in sorted(raw.glob("*form13f.zip")) if p.stem.replace("_form13f", "").lower() not in have]
    if len(todo) > 1 and workers > 1:
        from concurrent.futures import ProcessPoolExecutor

        log(f"parsing {len(todo)} quarterly files")
        with ProcessPoolExecutor(min(workers, len(todo))) as ex:  # about 3 GB of memory each at the peak
            done["parsed"] = list(ex.map(_parse, todo))
    else:
        done["parsed"] = [_parse(t) for t in todo]

    for c in sorted({f["cik"] for f in firms}):
        try:
            done["filings"] += read_new_filings(st, c, fetch_submissions=fetch_submissions, fetch_filing=fetch_filing, log=log)
        except Exception as exc:  # noqa: BLE001 - one firm failing never stops the others
            done["errors"].append(f"CIK {c}: {exc}")
    all_ciks = sorted({c for f in firms for c in (f["cik"], *f["former"])})
    held = st.read("holdings", [("cik", "in", all_ciks)])
    if len(held):
        try:
            done["tickers"] = cusip.update(root, set(held.loc[held["kind"] != "bond", "cusip"]) - set(by_hand), fetch=fetch_figi, log=log)
        except sources.SourceError as exc:
            done["errors"].append(f"tickers: {exc}")
    return done


def publish(home, root: Path, *, freeze: bool = False, prices: Callable | None = None) -> tuple[dict, Path | None]:
    """Build the newest watchlist, put it where the viewer reads it, and freeze it when asked."""
    w = watchlist.build(root, prices=prices)
    frozen = watchlist.freeze(root, w) if freeze else None
    w["logs"] = sorted(p.stem for p in (Path(root) / "log").glob("*.json"))
    out = Path(home.root) / LATEST
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(w), encoding="utf-8")
    tmp.replace(out)
    return w, frozen


def saved(home) -> dict | None:
    p = Path(home.root) / LATEST
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def status(home) -> str:
    root = folder(home.data_dir)
    st, w = Store(root), saved(home)
    p = st.read("prices")
    L = [f"13F store: {root}", f"- quarterly files parsed: {sum(not s.startswith('edgar_') for s in st.stems())}, single filings: "
         f"{sum(s.startswith('edgar_') for s in st.stems())}"]
    if len(p):
        L.append(f"- quarters: {p['period'].min():%Y-%m-%d} to {p['period'].max():%Y-%m-%d}")
    L.append(f"- watchlist: holdings of {w['period']}, built {w['built']}; frozen: {', '.join(w['logs']) or 'none'}; next deadline {w['next_deadline']}"
             if w else "- no watchlist yet")
    try:
        L.append(f"- firms followed: {len(load_firms(root)[0])}")
    except ValueError as exc:
        L.append(f"- {exc}")
    return "\n".join(L)


def report(done: dict) -> str:
    L = [f"Downloaded {len(done['downloaded'])} quarterly files, parsed {len(done['parsed'])}, read {len(done['filings'])} single filings, "
         f"asked for {done.get('tickers', {}).get('asked', 0)} tickers."]
    L += [f"- {p['file']}: holdings of {p['period']}, {p['filings']:,} filings, {p['units_fixed']} still in thousands, corrected" for p in done["parsed"]]
    return "\n".join(L + [f"ERROR {e}" for e in done["errors"]])


def main() -> int:
    import argparse
    import sys

    from sophie_code.config import Settings, init_home
    from sophie_code.quant.home import QuantHome

    from ..panel.sources import fetch_prices

    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--no-download", action="store_true")
    ap.add_argument("--freeze", action="store_true")
    ap.add_argument("--quarters", type=int, default=QUARTERS)
    a = ap.parse_args()
    init_home(Settings().home)  # loads SOPHIE's .env into the environment
    home = QuantHome.from_settings(Settings())
    if a.status:
        print(status(home))
        return 0
    root = folder(home.data_dir)
    done = sync(root, quarters=a.quarters, download=not a.no_download)
    print(report(done))
    w, frozen = publish(home, root, freeze=a.freeze, prices=fetch_prices)
    print(watchlist.to_text(w))
    if frozen:
        print(f"frozen: {frozen}")
    return 1 if done["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
