"""The quarterly watchlist: what each followed firm bought, added, cut and sold, how patient it is, and which stocks
several of them hold. A reading aid, not a signal: positions are up to 4.5 months old and shorts are not reported."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

from . import cusip as cu
from . import load_firms
from .store import Store, known_holdings

NOT_SHARES = re.compile(r"PFD|PREF|\bNT\b|NOTE|\*W|\bWT|WARRANT|RIGHT|\bPUT\b|\bCALL\b", re.I)  # in a class title
CHANGE = 0.10  # a share count within 10% is "held"
SPLIT_MIN_HOLDERS = 5
LIMITS = ["Positions are as of the quarter's end and filed up to 45 days later; short positions are not reported, so a "
          "long can be half of a hedge.",
          "Put and call options are listed apart: some filers state the value of the underlying shares.",
          "A merger or a move abroad can look like a sale plus a new position. \"new code\": same company, new security code, share change unknown. Companies bought or delisted since have a name but no ticker."]


def deadline(period) -> pd.Timestamp:
    """45 days after the quarter's end, moved to the next business day."""
    from pandas.tseries.holiday import USFederalHolidayCalendar

    d = pd.Timestamp(period) + pd.Timedelta(days=45)
    off = USFederalHolidayCalendar().holidays(d, d + pd.Timedelta(days=10))
    while d.weekday() >= 5 or d in off:
        d += pd.Timedelta(days=1)
    return d


def quarters_back(period, n: int) -> pd.Timestamp:
    return (pd.Timestamp(period).to_period("Q") - n).end_time.normalize()


def split_factors(before: pd.DataFrame, now: pd.DataFrame) -> dict[str, float]:
    """{cusip: new shares per old share} for splits, seen as the same jump in share count at most filers holding both
    quarters. before/now: cik, cusip, shares over ALL filers."""
    m = before.merge(now, on=["cik", "cusip"], suffixes=("_0", "_1"))
    m = m[(m["shares_0"] > 0) & (m["shares_1"] > 0)]
    m["r"] = m["shares_1"] / m["shares_0"]
    out = {}
    for c, r in m.groupby("cusip")["r"]:
        mid = r.median()
        if len(r) >= SPLIT_MIN_HOLDERS and not 0.8 < mid < 1.25 and ((r / mid - 1).abs() < 0.02).mean() >= 0.3:
            out[c] = float(mid)
    return out


def _book(h: pd.DataFrame, key: dict[str, str]) -> pd.DataFrame:
    """Stock rows by security key, with weights."""
    s = h[h["kind"] == "stock"].assign(key=lambda d: d["cusip"].map(key))
    b = s.groupby("key").agg(shares=("shares", "sum"), value=("value", "sum"), cusip=("cusip", "first"))
    b["weight"] = b["value"] / b["value"].sum() if b["value"].sum() else 0.0
    return b.sort_values("value", ascending=False)


def link_codes(old: pd.DataFrame, new: pd.DataFrame, ticker: dict[str, str], cls: dict[str, str]) -> pd.DataFrame:
    """The older book with changed security codes carried over. A reverse split or a move gives a company a new CUSIP;
    the first six characters (the issuer) stay. Linked only one to one, and only when the old code no longer has a US
    ticker, so selling one share class for another still shows as a trade."""
    share = lambda c: not NOT_SHARES.search(cls.get(c) or "")  # noqa: E731
    gone = old[[k not in new.index and not ticker.get(c) and share(c) for k, c in old["cusip"].items()]]
    came = new[[k not in old.index and share(c) for k, c in new["cusip"].items()]]
    a, b = gone["cusip"].str[:6], came["cusip"].str[:6]
    pairs = {k: b.index[b == i][0] for k, i in a.items() if (a == i).sum() == 1 and (b == i).sum() == 1}
    return old.assign(recoded=[k in pairs for k in old.index]).rename(index=pairs)


def _kept(old: pd.DataFrame, new: pd.DataFrame) -> float | None:
    """Share of the older book's value in names still held."""
    return float(old.loc[old.index.isin(new.index), "value"].sum() / old["value"].sum()) if len(old) and old["value"].sum() else None


def compare(prev: pd.DataFrame, now: pd.DataFrame, splits: dict[str, float]) -> list[dict]:
    rows = []
    for k in now.index.union(prev.index, sort=False):
        a, b = (prev.loc[k] if k in prev.index else None), (now.loc[k] if k in now.index else None)
        old = float(a["shares"]) * splits.get(a["cusip"], 1.0) if a is not None else 0.0
        new = float(b["shares"]) if b is not None else 0.0
        change = new / old - 1 if old else None
        recoded = a is not None and bool(a.get("recoded", False))
        action = ("new" if not old else "sold" if not new else "added" if change > CHANGE else "cut" if change < -CHANGE else "held")
        if recoded and a["cusip"] not in splits and action != "held":  # the ratio is unknown: do not invent a trade
            action, change = "new code", None
        rows.append({"key": k, "cusip": (b if b is not None else a)["cusip"], "action": action, "change": change, "shares": new,
                     "value": float(b["value"]) if b is not None else 0.0, "weight": float(b["weight"]) if b is not None else 0.0,
                     "weight_before": float(a["weight"]) if a is not None else 0.0,
                     "split": splits.get(a["cusip"]) if a is not None else None})
    return rows


def build(root: Path, period=None, *, prices=None) -> dict:
    """The watchlist for a quarter (default: the newest any followed firm reported). prices: callable(tickers, start) ->
    long bars (date, symbol, close), for the move since the quarter's end; None = leave it out."""
    root = Path(root)
    firms, by_hand = load_firms(root)
    st = Store(root)
    ciks = sorted({c for f in firms for c in (f["cik"], *f["former"])})
    filings = st.read("filings", [("cik", "in", ciks)])
    if not len(filings):
        raise ValueError("no filings stored for these firms: run the sync first")
    holds = st.read("holdings", [("cik", "in", ciks)])
    period = pd.Timestamp(period) if period else filings["period"].max()
    names = st.read("names", [("cusip", "in", sorted(holds["cusip"].unique()))]).drop_duplicates("cusip", keep="last").set_index("cusip").fillna("")
    figi = cu.load(root).set_index("cusip")
    ticker = {**{c: t for c, t in figi["ticker"].items() if t}, **by_hand}
    key = {c: ticker.get(c) or c for c in holds["cusip"].unique()}
    back = {n: quarters_back(period, n) for n in (1, 4, 8)}

    books, out = {}, []
    for f in firms:
        mine = filings[filings["cik"].isin([f["cik"], *f["former"]])]
        per = {}
        for n, q in {0: period, **back}.items():
            # the firm's current number first, then the older ones: never both, or a hand-over quarter counts twice
            for c in (f["cik"], *f["former"]):
                h, used = known_holdings(mine[mine["cik"] == c], holds[holds["cik"] == c], q)
                if len(used):
                    per[n] = (h, used)
                    break
        row = {k: f[k] for k in ("name", "group", "note", "cik", "top")}
        if 0 not in per:
            nt = mine[(mine["period"] == period) & mine["form"].str.startswith("13F-NT")].sort_values("filed")
            last = mine[mine["form"].str.startswith("13F-HR")]["period"].max()
            row["status"] = "moved" if len(nt) else "not filed"
            row["message"] = ((f"filed a notice only; reported by {nt.iloc[-1]['reported_by'] or 'another manager'}. Put that filer number in "
                               "cik and this one in former." if len(nt) else "no filing for this quarter (this is not a sale).")
                              + (f" Last holdings: {last:%Y-%m-%d}." if pd.notna(last) else ""))
            out.append(row)
            continue
        h, used = per[0]
        books[f["name"]] = {n: _book(x[0], key) for n, x in per.items()}
        now = books[f["name"]][0]
        for n in back:
            if n in per:
                books[f["name"]][n] = link_codes(books[f["name"]][n], now, ticker, names["cls"].to_dict())
        opts = h[h["kind"].isin(["put", "call"])]
        row.update(status="ok", filed=f"{used['filed'].min():%Y-%m-%d}", amended=len(used) > 1 or used.iloc[0]["form"].endswith("/A"),
                   value=float(now["value"].sum()), names=len(now), top10=float(now["weight"].head(10).sum()),
                   kept_1q=_kept(books[f["name"]][1], now) if 1 in per else None,
                   kept_1y=_kept(books[f["name"]][4], now) if 4 in per else None,
                   kept_2y=_kept(books[f["name"]][8], now) if 8 in per else None,
                   options=[{"ticker": ticker.get(r.cusip, ""), "name": names["name"].get(r.cusip, r.cusip), "kind": r.kind, "value": float(r.value)}
                            for r in opts.sort_values("value", ascending=False).head(10).itertuples()])
        out.append(row)

    used_cusips = sorted({c for b in books.values() for n in (0, 1) if n in b for c in b[n]["cusip"]})
    cols = lambda q: st.read("holdings", [("cusip", "in", used_cusips), ("period", "==", q), ("kind", "==", "stock")]  # noqa: E731
                             )[["cik", "cusip", "accession", "shares"]].drop_duplicates(["cik", "cusip"])
    splits = split_factors(cols(back[1]), cols(period)) if used_cusips else {}

    shared: dict[str, dict] = {}
    for row in out:
        if row["status"] != "ok":
            continue
        b = books[row["name"]]
        prev = b.get(1)
        moves = compare(prev if prev is not None else b[0].iloc[0:0], b[0], splits)
        top = set(b[0].index[: row["top"]] if row["top"] else b[0].index)
        for m in moves:
            m["ticker"] = ticker.get(m["cusip"], "")
            m["name"] = str(names["name"].get(m["cusip"], m["cusip"]))
            m["cls"] = str(names["cls"].get(m["cusip"]) or "")
            m["idea"] = m["key"] in top
            if prev is None:
                m.update(action="held", change=None)  # nothing to compare with: do not call everything new
            if m["idea"]:
                s = shared.setdefault(m["key"], {"ticker": m["ticker"], "name": m["name"], "firms": []})
                s["firms"].append({"firm": row["name"], "weight": m["weight"], "action": m["action"]})
        row["no_previous"] = prev is None
        row["positions"] = moves
        row["with_ticker"] = sum(m["value"] for m in moves if m["ticker"]) / row["value"] if row["value"] else None

    since = {}
    if prices is not None:
        want = sorted({m["ticker"] for r in out for m in r.get("positions", []) if m["ticker"] and m["idea"]})
        bars = prices(want, f"{period - pd.Timedelta(days=7):%Y-%m-%d}") if want else pd.DataFrame()
        for sym, g in (bars.sort_values("date").groupby("symbol") if len(bars) else []):
            then = g[g["date"] <= period]["adj_close"]
            if len(then) and then.iloc[-1] > 0:
                since[sym] = float(g["adj_close"].iloc[-1] / then.iloc[-1] - 1)
    for r in out:
        for m in r.get("positions", []):
            m["since"] = since.get(m["ticker"])
    several = [{**s, "since": since.get(s["ticker"])} for s in shared.values() if len(s["firms"]) > 1]
    several.sort(key=lambda s: (-len(s["firms"]), -sum(f["weight"] for f in s["firms"])))
    return {"period": f"{period:%Y-%m-%d}", "deadline": f"{deadline(period):%Y-%m-%d}", "built": pd.Timestamp.now().isoformat(timespec="seconds"),
            "next_deadline": f"{deadline(quarters_back(period, -1)):%Y-%m-%d}", "firms": out, "shared": several, "limits": LIMITS}


def freeze(root: Path, w: dict, today=None) -> Path:
    """Save the quarter's watchlist once, for a later honest test. Never overwritten; refused before the deadline."""
    today = pd.Timestamp(today) if today else pd.Timestamp.now().normalize()
    if today <= pd.Timestamp(w["deadline"]):
        raise ValueError(f"the filing deadline is {w['deadline']}: freeze the day after, when every firm has filed")
    path = Path(root) / "log" / f"{w['period']}.json"
    if path.exists():
        raise ValueError(f"{path} exists already; a frozen watchlist is never changed")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**w, "frozen": f"{today:%Y-%m-%d}"}, indent=1), encoding="utf-8")
    return path


def _p(x, d=0) -> str:
    return "-" if x is None else f"{x * 100:.{d}f}%"


def to_text(w: dict, firm: str = "") -> str:
    """Markdown for SOPHIE: the overview, or one firm in detail."""
    L = [f"# 13F watchlist, holdings of {w['period']} (filing deadline {w['deadline']}; next {w['next_deadline']})"]
    if firm:
        hit = [r for r in w["firms"] if firm.lower() in r["name"].lower()]
        if not hit:
            raise ValueError(f"no followed firm matches {firm!r}: {', '.join(r['name'] for r in w['firms'])}")
        for r in hit:
            L.append(f"\n## {r['name']} ({r['group']})")
            if r["status"] != "ok":
                L.append(f"{r['status']}: {r['message']}")
                continue
            L.append(f"Filed {r['filed']}{', amended' if r['amended'] else ''}; ${r['value'] / 1e9:.2f}bn in {r['names']} stocks, top 10 {_p(r['top10'])}; "
                     f"still held of the book 1 quarter / 1 year / 2 years ago: {_p(r['kept_1q'])} / {_p(r['kept_1y'])} / {_p(r['kept_2y'])}")
            L += ["| stock | action | share change | weight | before | since quarter end |", "|---|---|---|---|---|---|"]
            L += [f"| {m['ticker'] or 'no US listing:'} {m['name']}{'' if m['ticker'] else ' (' + m['cls'] + ')'} | {m['action']} | {_p(m['change'])} | {_p(m['weight'], 1)} | {_p(m['weight_before'], 1)} | {_p(m['since'])} |"
                  for m in r["positions"][:60]]
            if r["options"]:
                L.append("Options (not in the weights): " + "; ".join(f"{o['kind']} {o['ticker'] or o['name']} ${o['value'] / 1e6:.0f}m" for o in r["options"]))
    else:
        L += ["| firm | group | $bn | stocks | top 10 | kept 1y | new | sold |", "|---|---|---|---|---|---|---|---|"]
        for r in w["firms"]:
            if r["status"] != "ok":
                L.append(f"| {r['name']} | {r['group']} | {r['status']}: {r['message']} | | | | | |")
                continue
            pick = lambda a: ", ".join(m["ticker"] or m["name"] for m in r["positions"] if m["action"] == a)  # noqa: E731
            short = lambda s: s if len(s) < 90 else s[:87] + "..."  # noqa: E731
            L.append(f"| {r['name']} | {r['group']} | {r['value'] / 1e9:.2f} | {r['names']} | {_p(r['top10'])} | {_p(r['kept_1y'])} | {short(pick('new'))} | {short(pick('sold'))} |")
        L.append("\n## Among the main positions of several firms")
        L += [f"- {s['ticker'] or s['name']} ({s['name']}): " + ", ".join(f"{f['firm']} {_p(f['weight'], 1)} {f['action']}" for f in s["firms"])
              + f"; since quarter end {_p(s['since'])}" for s in w["shared"][:25]] or ["- none"]
    return "\n".join(L + ["", *(f"Note: {n}" for n in w["limits"])])
