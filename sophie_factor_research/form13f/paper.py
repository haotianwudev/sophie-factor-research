"""A paper record of copying chosen 13F filers: after each filing deadline their largest stocks are written down, and
from then on followed at market prices beside a benchmark. No money, no broker.

    uv run python -m sophie_factor_research.form13f.paper            # record what is due, refresh prices, show
    uv run python -m sophie_factor_research.form13f.paper --preview  # the books of the newest quarter, nothing saved

Files under <SOPHIE_QUANT_DATA>/form13f/paper/:
    paper.toml            whom to follow and the rules (private, like firms.toml)
    <cik>/<period>.json   one book per filer and quarter, never changed once written
    prices.parquet        date, symbol, close, adj_close (a stock Yahoo later drops keeps its old prices)

No hindsight: a book is bought at the first market close after the moment it was written down, and only the newest
quarter is ever recorded, so a missed quarter stays missed (the old book is kept)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

from . import cusip as cu
from . import sources
from .store import Store, known_holdings
from .sync import read_new_filings
from .watchlist import NOT_SHARES, deadline, quarters_back

EXAMPLE = '''# Paper record of copied 13F filers. Settle it before the first quarter; changing it later spoils the test.
first = "2026-12-31"   # the first quarter to record (its books are bought after the February deadline)
top = 10               # largest stocks of each filer, equal money
cost = 0.0020          # one way, as a share of what is traded
benchmark = "SPY"
cash = "BIL"           # T-bill fund: the return without risk, for the Sharpe

[[manager]]
name = "Berkshire Hathaway"
cik = 1067983
group = "chosen"       # groups are averaged and compared, e.g. chosen against random
'''
DEFAULTS = {"top": 10, "cost": 0.0020, "benchmark": "SPY", "cash": "BIL"}
COMPANY = {"Common Stock", "Depositary Receipt", "REIT"}  # OpenFIGI types; funds are not a manager's stock picks
YEAR, MIN_DAYS = 252, 252  # no Sharpe on less than a year
SPLITS = np.array([*range(2, 11), 15, 20, 25, 30, 40, 50, 1.5])


def folder(root: Path) -> Path:
    return Path(root) / "paper"


def load(root: Path) -> dict:
    import tomllib

    path = folder(root) / "paper.toml"
    if not path.is_file():
        raise ValueError(f"no paper record yet: {path}. Create it like this:\n{EXAMPLE}")
    cfg = {**DEFAULTS, **tomllib.loads(path.read_text(encoding="utf-8"))}
    managers = cfg.pop("manager", [])
    if unknown := set(cfg) - set(DEFAULTS) - {"first"}:
        raise ValueError(f"{path}: unknown setting {sorted(unknown)}")
    if "first" not in cfg or not managers:
        raise ValueError(f"{path} needs first = \"<quarter end>\" and at least one [[manager]]")
    if any(not m.get("name") or not isinstance(m.get("cik"), int) for m in managers) or len({m["cik"] for m in managers}) < len(managers):
        raise ValueError(f"{path}: every [[manager]] needs a name and its own numeric cik")
    return {**cfg, "first": pd.Timestamp(cfg["first"]), "managers": [{"group": "chosen", **m} for m in managers]}


def newest_quarter(now: pd.Timestamp) -> pd.Timestamp:
    """The last quarter whose filing deadline is over (the day after it at the earliest)."""
    p = quarters_back(now, 1)
    return p if now.normalize() > deadline(p) else quarters_back(p, 1)


def books(root: Path, cik: int) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((folder(root) / str(cik)).glob("*.json"))]


def make_book(root: Path, m: dict, period: pd.Timestamp, top: int, *, fetch_prices: Callable, fetch_submissions: Callable,
              fetch_filing: Callable, fetch_figi: Callable, log: Callable = print) -> dict:
    """The filer's `top` largest stocks as filed until now. A fund, a stock without a US ticker, or one whose
    ticker trades at another price than the filing says, is passed over and named."""
    st = Store(root)
    read_new_filings(st, m["cik"], since=period, fetch_submissions=fetch_submissions, fetch_filing=fetch_filing, log=log)
    f = st.read("filings", [("cik", "==", m["cik"])])
    h, used = known_holdings(f, st.read("holdings", [("cik", "==", m["cik"])]), period) if len(f) else (f, f)
    if not len(used):
        raise ValueError(f"{m['name']} has not filed its holdings of {period:%Y-%m-%d} (yet)")
    h = h[(h["kind"] == "stock") & (h["shares"] > 0) & (h["value"] > 0)].sort_values("value", ascending=False)
    total, h = h["value"].sum(), h.head(3 * top)
    names = st.read("names", [("cusip", "in", sorted(h["cusip"]))]).drop_duplicates("cusip", keep="last").set_index("cusip")
    cu.update(root, set(h["cusip"]), fetch=fetch_figi, log=log)
    codes = cu.load(root).set_index("cusip")
    ticker, kind = codes["ticker"].to_dict(), codes["sectype"].to_dict()
    px = fetch_prices(sorted({ticker[c] for c in h["cusip"] if ticker.get(c)}), f"{period - pd.Timedelta(days=7):%Y-%m-%d}")
    then = px[px["date"] <= period].sort_values("date").groupby("symbol")["close"].last()
    stocks, passed = [], []
    for r in h.itertuples():
        t, name = ticker.get(r.cusip) or "", str(names["name"].get(r.cusip, r.cusip))
        ratio = r.value / r.shares / then[t] if t in then.index else np.nan
        same = abs(ratio - 1) <= 0.05 or min(abs(ratio / SPLITS - 1).min(), abs(ratio * SPLITS - 1).min()) <= 0.02  # or split since
        why = ("not a share" if NOT_SHARES.search(str(names["cls"].get(r.cusip, "") or "")) else "no US ticker" if not t else "a fund or partnership" if kind.get(r.cusip) not in COMPANY
               else "no price" if not np.isfinite(ratio) else "ticker trades at another price" if not same else "")
        (passed if why else stocks).append({"cusip": r.cusip, "ticker": t, "name": name, "weight_in_filing": r.value / total, **({"why": why} if why else {})})
        if len(stocks) == top:
            break
    if not stocks:
        raise ValueError(f"{m['name']}: none of its largest holdings can be priced")
    return {"name": m["name"], "cik": m["cik"], "period": f"{period:%Y-%m-%d}", "filed": f"{used['filed'].max():%Y-%m-%d}",
            "accessions": sorted(used["accession"]), "stocks": stocks, "passed_over": passed}


def record(root: Path, now=None, **fetchers) -> dict:
    """Write down every filer's book of the newest quarter once. {"new": [...], "errors": [...]}"""
    cfg, now = load(root), pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz="America/New_York")
    period, done = newest_quarter(now.tz_localize(None)), {"new": [], "errors": []}
    if period < cfg["first"]:
        return done
    for m in cfg["managers"]:
        path = folder(root) / str(m["cik"]) / f"{period:%Y-%m-%d}.json"
        if path.exists():
            continue
        try:
            b = make_book(root, m, period, cfg["top"], **fetchers)
        except Exception as exc:  # noqa: BLE001 - one filer failing never stops the others; it is tried again next time
            done["errors"].append(str(exc))
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({**b, "recorded": now.isoformat(timespec="seconds")}, indent=1), encoding="utf-8")
        tmp.replace(path)
        done["new"].append(m["name"])
    return done


def refresh_prices(root: Path, cfg: dict, fetch_prices: Callable) -> pd.DataFrame:
    path = folder(root) / "prices.parquet"
    old = pd.read_parquet(path) if path.is_file() else pd.DataFrame(columns=["date", "symbol", "close", "adj_close"])
    all_books = [b for m in cfg["managers"] for b in books(root, m["cik"])]
    if not all_books:
        return old
    want = sorted({s["ticker"] for b in all_books for s in b["stocks"]} | {cfg["benchmark"], cfg["cash"]})
    start = min(pd.Timestamp(b["recorded"]) for b in all_books).tz_localize(None) - pd.Timedelta(days=7)
    new = fetch_prices(want, f"{start:%Y-%m-%d}")[["date", "symbol", "close", "adj_close"]]
    out = pd.concat([old[~old["symbol"].isin(new["symbol"])], new], ignore_index=True) if len(old) else new
    tmp = path.with_suffix(".tmp")
    out.to_parquet(tmp, index=False)
    tmp.replace(path)
    return out


def returns(book_list: list[dict], P: pd.DataFrame, cost: float) -> pd.Series:
    """Daily returns after costs. P: adjusted closes, dates x symbols. Equal money at each book's purchase, then left
    alone until the next one; a stock whose prices stop keeps its last value."""
    closes = P.index.tz_localize("America/New_York") + pd.Timedelta(hours=16)
    buys = [(int(closes.searchsorted(pd.Timestamp(b["recorded"]), side="right")), b) for b in book_list]
    buys = [(i, b) for i, b in buys if i < len(P)]
    X, held, out = P.ffill(), pd.Series(dtype=float), []
    for k, (i, b) in enumerate(buys):
        t = list(dict.fromkeys(s["ticker"] for s in b["stocks"] if s["ticker"] in X and X[s["ticker"]].iloc[i] > 0))
        w = pd.Series(1 / len(t), index=t) if t else pd.Series(dtype=float)
        fee = cost * w.sub(held, fill_value=0).abs().sum()
        j = buys[k + 1][0] if k + 1 < len(buys) else len(P) - 1
        v = (X[t].iloc[i:j + 1] / X[t].iloc[i]).mul(w).sum(axis=1) if t else pd.Series(1.0, index=X.index[i:j + 1])
        r = (v / v.shift()).iloc[1:] - 1
        if len(r):
            r.iloc[0] -= fee
            held = w * X[t].iloc[j] / X[t].iloc[i] / v.iloc[-1] if t else w
            out.append(r)
    return pd.concat(out) if out else pd.Series(dtype=float)


def _line(name: str, group: str, r: pd.Series, bench: pd.Series, cash: pd.Series) -> dict:
    b, c = bench.reindex(r.index).fillna(0), cash.reindex(r.index).fillna(0)
    sharpe = lambda x: float((x - c).mean() / (x - c).std() * np.sqrt(YEAR)) if len(r) >= MIN_DAYS else None  # noqa: E731
    v = (1 + r).cumprod()
    return {"name": name, "group": group, "from": f"{r.index[0]:%Y-%m-%d}" if len(r) else None, "to": f"{r.index[-1]:%Y-%m-%d}" if len(r) else None,
            "days": len(r), "gain": float(v.iloc[-1] - 1) if len(r) else None, "benchmark_gain": float((1 + b).prod() - 1) if len(r) else None,
            "sharpe": sharpe(r), "benchmark_sharpe": sharpe(b), "correlation": float(r.corr(b)) if len(r) >= MIN_DAYS else None,
            "worst_fall": float((v / v.cummax().clip(lower=1) - 1).min()) if len(r) else None}


def result(root: Path, cfg: dict, prices: pd.DataFrame, now: pd.Timestamp) -> dict:
    lines, by_group = [], {}
    if len(prices):
        P = prices.pivot(index="date", columns="symbol", values="adj_close").sort_index()
        P = P[P[cfg["benchmark"]].notna()]
        bench, cash = P[cfg["benchmark"]].pct_change(), P[cfg["cash"]].ffill().pct_change()
        for m in cfg["managers"]:
            r = returns(books(root, m["cik"]), P, cfg["cost"])
            lines.append(_line(m["name"], m["group"], r, bench, cash))
            if len(r):
                by_group.setdefault(m["group"], []).append(r)
        lines += [_line(f"average of {g} ({len(rs)})", g, pd.concat(rs, axis=1).mean(axis=1), bench, cash) for g, rs in by_group.items() if len(rs) > 1]
    p = max(quarters_back(newest_quarter(now), -1), cfg["first"])
    return {"first": f"{cfg['first']:%Y-%m-%d}", "next_quarter": f"{p:%Y-%m-%d}", "next_run": f"{deadline(p) + pd.Timedelta(days=1):%Y-%m-%d}", "benchmark": cfg["benchmark"], "top": cfg["top"],
            "cost": cfg["cost"], "managers": [{**m, "books": books(root, m["cik"])} for m in cfg["managers"]], "lines": lines}


def update(root: Path, now=None, *, fetch_prices: Callable | None = None, fetch_submissions: Callable = sources.fetch_submissions,
           fetch_filing: Callable = sources.fetch_filing, fetch_figi: Callable = sources.fetch_figi, log: Callable = print) -> dict:
    """Record what is due, refresh the prices, and say how every filer did."""
    if fetch_prices is None:
        from ..panel.sources import fetch_prices
    now = pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz="America/New_York")
    done = record(root, now, fetch_prices=fetch_prices, fetch_submissions=fetch_submissions, fetch_filing=fetch_filing, fetch_figi=fetch_figi, log=log)
    cfg = load(root)
    return {**result(root, cfg, refresh_prices(root, cfg, fetch_prices), now.tz_localize(None)), **done}


def _book_text(b: dict) -> str:
    skip = "; ".join(f"{s['ticker'] or s['name']} ({s['why']})" for s in b["passed_over"])
    return (f"- {b['name']}, holdings of {b['period']}, filed {b['filed']}: " + ", ".join(f"{s['ticker']} {s['weight_in_filing']:.0%}" for s in b["stocks"])
            + (f". Passed over: {skip}" if skip else ""))


def to_text(r: dict) -> str:
    pc = lambda x, f="{:+.1%}": "-" if x is None else f.format(x)  # noqa: E731
    L = [f"# Paper record: copying {len(r['managers'])} filers' {r['top']} largest stocks (equal money, {r['cost']:.2%} cost one way, no real money)"]
    L += [f"Recorded now: {', '.join(r['new'])}"] if r["new"] else []
    L += [f"NOT RECORDED: {e}" for e in r["errors"]]
    if not any(m["books"] for m in r["managers"]):
        L.append(f"Nothing recorded yet. The first quarter is {r['first']}: run this on or soon after {r['next_run']}.")
        return "\n".join(L + ["Followed: " + ", ".join(f"{m['name']} ({m['group']})" for m in r["managers"])])
    L += [f"| filer | group | from | gain | {r['benchmark']} | Sharpe | {r['benchmark']} | correlation | worst fall |", "|---|---|---|---|---|---|---|---|---|"]
    L += [f"| {x['name']} | {x['group']} | {x['from'] or 'not bought yet'} | {pc(x['gain'])} | {pc(x['benchmark_gain'])} | {pc(x['sharpe'], '{:.2f}')} | "
          f"{pc(x['benchmark_sharpe'], '{:.2f}')} | {pc(x['correlation'], '{:.2f}')} | {pc(x['worst_fall'])} |" for x in r["lines"]]
    L += ["", "Books now (weight = in the filing):"] + [_book_text(m["books"][-1]) for m in r["managers"] if m["books"]]
    return "\n".join(L + ["", f"Next: record the holdings of {r['next_quarter']} on or soon after {r['next_run']}. Sharpe and correlation appear after a year; "
                          "a year or two cannot prove skill."])


def main() -> int:
    import argparse
    import sys

    from sophie_code.config import Settings, init_home
    from sophie_code.quant.home import QuantHome

    from ..panel.sources import fetch_prices
    from . import folder as f13

    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--preview", action="store_true")
    a = ap.parse_args()
    init_home(Settings().home)  # loads SOPHIE's .env into the environment
    root = f13(QuantHome.from_settings(Settings()).data_dir)
    if not a.preview:
        r = update(root)
        print(to_text(r))
        return 1 if r["errors"] else 0
    cfg, bad = load(root), 0
    for m in cfg["managers"]:
        try:
            print(_book_text(make_book(root, m, newest_quarter(pd.Timestamp.now()), cfg["top"], fetch_prices=fetch_prices, fetch_submissions=sources.fetch_submissions,
                                       fetch_filing=sources.fetch_filing, fetch_figi=sources.fetch_figi)))
        except Exception as exc:  # noqa: BLE001
            bad += 1
            print(f"- FAILED {exc}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
