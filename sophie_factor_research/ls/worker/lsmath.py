"""The long/short math, pandas and numpy only, on wide frames (index = trading dates, columns = symbols).
Imported by the worker (inside the qlib environment) and by the tests (in SOPHIE's); it imports nothing else.

Timing, everywhere: a score is known at the close of a rebalance date t; the portfolio trades at the close
`lag` trading days later (d0) and is held to the next trade date d1. Forward returns for IC and quintiles use
the same d0 -> d1 window, so research and backtest see exactly the returns the portfolio would earn.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# ---- preprocessing (layer 2) --------------------------------------------------------------------------


def clip_rank(raw: pd.DataFrame, lo: float = 0.01, hi: float = 0.99) -> pd.DataFrame:
    """Per date: clip to the [lo, hi] quantiles (winsorize), then rank to (-0.5, 0.5]. Rank is invariant to
    clipping, but clipping first keeps the step explicit for z-score users; NaN stays NaN."""
    q = raw.quantile([lo, hi], axis=1).T
    clipped = raw.clip(lower=q[lo], upper=q[hi], axis=0)
    return clipped.rank(axis=1, pct=True) - 0.5


def composite(ranked: dict[str, pd.DataFrame], signs: dict[str, int], min_share: float = 0.5) -> pd.DataFrame:
    """Equal-weight average of the signed ranks; a stock needs at least `min_share` of the factors that day."""
    stack = [ranked[f] * signs[f] for f in ranked]
    total = sum(s.fillna(0.0) for s in stack)
    count = sum(s.notna().astype(float) for s in stack)
    score = total / count.replace(0, np.nan)
    return score.where(count >= max(1.0, min_share * len(stack)))


# ---- dates and forward returns ----------------------------------------------------------------------


def rebalance_dates(dates: pd.DatetimeIndex, freq: str = "M") -> pd.DatetimeIndex:
    """The last trading day of each month (M) or week (W) in `dates`."""
    s = pd.Series(dates, index=dates)
    key = s.dt.to_period("M" if freq == "M" else "W")
    return pd.DatetimeIndex(s.groupby(key).max().values)


def trade_windows(dates: pd.DatetimeIndex, rebal: pd.DatetimeIndex, lag: int = 1) -> list[tuple]:
    """[(t, d0, d1)]: signal date, trade date (lag days later), next trade date (or the last date)."""
    pos = {d: i for i, d in enumerate(dates)}
    trades = [(t, dates[pos[t] + lag]) for t in rebal if pos[t] + lag < len(dates)]
    out = []
    for k, (t, d0) in enumerate(trades):
        d1 = trades[k + 1][1] if k + 1 < len(trades) else dates[-1]
        if d1 > d0:
            out.append((t, d0, d1))
    return out


def window_returns(close: pd.DataFrame, windows: list[tuple]) -> pd.DataFrame:
    """Rows = signal dates t; each stock's return from d0 to d1 (NaN when either close is missing)."""
    rows = {t: close.loc[d1] / close.loc[d0] - 1 for t, d0, d1 in windows}
    return pd.DataFrame(rows).T


def horizon_returns(close: pd.DataFrame, signal_dates, horizon: int, lag: int = 1) -> pd.DataFrame:
    """Rows = signal dates; the return from lag to lag + horizon trading days later."""
    pos = {d: i for i, d in enumerate(close.index)}
    rows = {}
    for t in signal_dates:
        i0, i1 = pos[t] + lag, pos[t] + lag + horizon
        if i1 < len(close.index):
            rows[t] = close.iloc[i1] / close.iloc[i0] - 1
    return pd.DataFrame(rows).T


# ---- research statistics --------------------------------------------------------------------------------


def rank_ic(score: pd.DataFrame, fwd: pd.DataFrame, min_names: int = 20) -> pd.Series:
    """Per date: Spearman correlation of the score with the forward return across stocks."""
    out = {}
    for t in fwd.index.intersection(score.index):
        a, b = score.loc[t], fwd.loc[t]
        ok = a.notna() & b.notna()
        if ok.sum() >= min_names:
            out[t] = a[ok].rank().corr(b[ok].rank())
    return pd.Series(out, dtype=float)


def ic_summary(ic: pd.Series, periods_per_year: float) -> dict:
    ic = ic.dropna()
    if ic.empty:
        return {"ic_mean": None, "ic_ir": None, "ic_hit": None, "ic_t": None, "ic_periods": 0}
    sd = ic.std()
    return {"ic_mean": float(ic.mean()), "ic_ir": float(ic.mean() / sd * np.sqrt(periods_per_year)) if sd else None,
            "ic_hit": float((ic > 0).mean()), "ic_t": float(ic.mean() / sd * np.sqrt(len(ic))) if sd else None,
            "ic_periods": int(len(ic))}


def quantile_returns(score: pd.DataFrame, fwd: pd.DataFrame, n: int = 5, min_names: int = 20) -> pd.DataFrame:
    """Rows = dates, columns Q1 (lowest score) .. Qn: the equal-weight mean forward return of each bucket."""
    rows = {}
    for t in fwd.index.intersection(score.index):
        a, b = score.loc[t], fwd.loc[t]
        ok = a.notna() & b.notna()
        if ok.sum() < max(min_names, n):
            continue
        buckets = pd.qcut(a[ok].rank(method="first"), n, labels=[f"Q{i}" for i in range(1, n + 1)])
        rows[t] = b[ok].groupby(buckets, observed=False).mean()
    return pd.DataFrame(rows).T


def rank_autocorr(score: pd.DataFrame, dates) -> float | None:
    """Mean Spearman correlation of the score with itself one rebalance later: high = slow, cheap to trade."""
    dates = [d for d in dates if d in score.index]
    vals = []
    for a, b in zip(dates, dates[1:]):
        x, y = score.loc[a], score.loc[b]
        ok = x.notna() & y.notna()
        if ok.sum() >= 20:
            vals.append(x[ok].rank().corr(y[ok].rank()))
    return float(np.mean(vals)) if vals else None


def factor_correlation(ranked: dict[str, pd.DataFrame], dates) -> pd.DataFrame:
    """Mean cross-sectional correlation between factors' ranks over the given dates."""
    names = list(ranked)
    out = pd.DataFrame(np.eye(len(names)), index=names, columns=names)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            vals = []
            for t in dates:
                if t in ranked[a].index and t in ranked[b].index:
                    x, y = ranked[a].loc[t], ranked[b].loc[t]
                    ok = x.notna() & y.notna()
                    if ok.sum() >= 20:
                        vals.append(x[ok].corr(y[ok]))
            out.loc[a, b] = out.loc[b, a] = float(np.mean(vals)) if vals else np.nan
    return out


# ---- the backtest (layer 5) -------------------------------------------------------------------------------


def quantile_weights(score: pd.Series, quantile: float = 0.2, sector: pd.Series | None = None) -> pd.Series:
    """Signed weights: long the top `quantile` of `score`, short the bottom, equal weight, 1x per side. With
    `sector`, the top and bottom are taken within each sector (same count long and short in every sector: a
    sector-neutral book)."""
    s = score.dropna()
    if sector is None:
        groups = {None: s}
    else:
        sec = sector.reindex(s.index)
        s = s[sec.notna()]
        groups = dict(tuple(s.groupby(sec[s.index])))
    longs, shorts = [], []
    for g in groups.values():
        k = int(np.floor(len(g) * quantile))
        if k < 1:
            continue
        ranked = g.sort_values()
        longs += list(ranked.index[-k:])
        shorts += list(ranked.index[:k])
    if not longs:
        return pd.Series(dtype=float)
    return pd.concat([pd.Series(1.0 / len(longs), index=longs), pd.Series(-1.0 / len(shorts), index=shorts)])


def simulate(close: pd.DataFrame, windows: list[tuple], build, cost_bps: float = 5.0, borrow_bps: float = 50.0,
             capital: float = 1_000_000.0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Hold any signed weights (shares of equity) from each trade date d0 to the next, drifting with prices.
    `build(t, d0, prev)` gives the target weights for signal date t (prev: the drifted weights held into d0, or
    None) or None to stay out. Costs: `cost_bps` per side of every dollar traded; borrow: `borrow_bps` a year on the
    short side's value. A missing price inside a window counts as no move (the stock left the data).

    Returns (daily, periods): daily = equity, ls_ret, long_ret, short_ret (each basket's own return), cost, borrow;
    periods = per signal date: n_long, n_short, gross, net, turnover, long_ret, short_ret."""
    r = close.pct_change(fill_method=None).fillna(0.0)
    equity = capital
    daily, periods = [], []
    prev = None  # pd.Series of drifted weights at the end of the last window
    for t, d0, d1 in windows:
        w = build(t, d0, prev)
        if w is None or not len(w):
            continue
        w = w[close.loc[d0, w.index].notna().values]
        if not len(w):
            continue
        turnover = _turnover(prev, w)
        cost = equity * turnover * cost_bps / 1e4
        equity -= cost
        days = r.loc[(r.index > d0) & (r.index <= d1), list(w.index)]
        growth = (1 + days).cumprod()
        e0 = equity
        lw, sw = w[w > 0], w[w < 0]
        lv = (growth[lw.index] * lw).sum(axis=1) / lw.sum() if len(lw) else pd.Series(1.0, index=days.index)
        sv = (growth[sw.index] * sw).sum(axis=1) / sw.sum() if len(sw) else pd.Series(1.0, index=days.index)
        pnl = (growth - 1).mul(w, axis=1).sum(axis=1) * e0  # dollars, cumulative within the window
        short_value = (growth[sw.index] * -sw).sum(axis=1) * e0 if len(sw) else pd.Series(0.0, index=days.index)
        prev_lv, prev_sv, prev_short, borrow_total, first = 1.0, 1.0, float(-sw.sum()) * e0, 0.0, True
        for d in days.index:
            borrow = prev_short * borrow_bps / 1e4 / 252
            borrow_total += borrow
            new_equity = e0 + pnl[d] - borrow_total
            daily.append({"date": d, "equity": new_equity, "ls_ret": new_equity / equity - 1,
                          "long_ret": lv[d] / prev_lv - 1, "short_ret": sv[d] / prev_sv - 1,
                          "cost": cost if first else 0.0, "borrow": borrow})
            equity, prev_lv, prev_sv, prev_short, first = new_equity, lv[d], sv[d], short_value[d], False
        if len(days):
            prev = w * growth.iloc[-1] * e0 / equity
        periods.append({"date": t, "trade_date": d0, "n_long": int((w > 0).sum()), "n_short": int((w < 0).sum()),
                        "gross": float(w.abs().sum()), "net": float(w.sum()), "turnover": turnover,
                        "long_ret": float(lv.iloc[-1] - 1) if len(days) else 0.0,
                        "short_ret": float(sv.iloc[-1] - 1) if len(days) else 0.0})
    return pd.DataFrame(daily).set_index("date"), pd.DataFrame(periods).set_index("date") if periods else pd.DataFrame()


def long_short(close: pd.DataFrame, score: pd.DataFrame, eligible: pd.DataFrame, windows: list[tuple],
               quantile: float = 0.2, cost_bps: float = 5.0, borrow_bps: float = 50.0,
               capital: float = 1_000_000.0, sector: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Dollar-neutral quantile long/short on `score` among `eligible` stocks (sector-neutral with `sector`)."""
    def build(t, d0, prev):
        if t not in score.index:
            return None
        s = score.loc[t].where(eligible.loc[t].fillna(False).astype(bool)) if t in eligible.index else score.loc[t]
        return quantile_weights(s, quantile, sector.loc[t] if sector is not None and t in sector.index else None)
    return simulate(close, windows, build, cost_bps, borrow_bps, capital)


def _turnover(prev: pd.Series | None, target: pd.Series) -> float:
    if prev is None:
        return float(target.abs().sum())
    names = prev.index.union(target.index)
    return float((target.reindex(names, fill_value=0.0) - prev.reindex(names, fill_value=0.0)).abs().sum())


# ---- layer 2 extras: sector neutralization, IC-weighted composite ---------------------------------------------


def sector_demean(ranked: pd.DataFrame, sector: pd.DataFrame) -> pd.DataFrame:
    """Each date's ranks minus their sector's mean that date: what is left is the stock's standing inside its
    sector (stocks without a sector drop out)."""
    out = {}
    for t in ranked.index:
        row, sec = ranked.loc[t], sector.loc[t].reindex(ranked.columns) if t in sector.index else None
        if sec is None:
            continue
        ok = row.notna() & sec.notna()
        out[t] = (row[ok] - row[ok].groupby(sec[ok]).transform("mean")).reindex(ranked.columns)
    return pd.DataFrame(out).T.reindex(index=ranked.index, columns=ranked.columns)


def ic_weighted(ranked: dict[str, pd.DataFrame], signs: dict[str, int], fwd: pd.DataFrame, windows: list[tuple],
                lookback: int = 36, min_periods: int = 12) -> tuple[pd.DataFrame, pd.DataFrame]:
    """A composite whose weights are each factor's trailing mean rank IC (negative ICs weigh 0), using only windows
    that ended by the signal date, so the weights never see the period they score. Before `min_periods` finished
    windows: equal weights. Returns (score, weights per signal date)."""
    ends = {t: d1 for t, _, d1 in windows}
    ics = {f: rank_ic(ranked[f] * signs[f], fwd) for f in ranked}
    scores, wrows = {}, {}
    dates = [t for t in ranked[next(iter(ranked))].index]
    for t in dates:
        done = [t2 for t2, d1 in ends.items() if d1 <= t]
        done = done[-lookback:]
        if len(done) >= min_periods:
            w = {f: max(0.0, float(ics[f].reindex(done).mean())) if len(ics[f].reindex(done).dropna()) else 0.0 for f in ranked}
        else:
            w = {}
        if not w or sum(w.values()) == 0:
            w = dict.fromkeys(ranked, 1.0)
        total = sum(w.values())
        w = {f: v / total for f, v in w.items()}
        wrows[t] = w
        parts = [ranked[f].loc[t] * signs[f] * w[f] for f in ranked if w[f] > 0]
        cover = sum(ranked[f].loc[t].notna().astype(float) * w[f] for f in ranked if w[f] > 0)
        scores[t] = sum(p.fillna(0.0) for p in parts) / cover.replace(0, np.nan)
    return pd.DataFrame(scores).T, pd.DataFrame(wrows).T


# ---- what the book bets on -----------------------------------------------------------------------------------------


def exposures(weights: dict, ranked: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Per signal date and style factor: the book's exposure = sum of weight x the stock's rank (-0.5..0.5) of the
    factor's raw value. With 1x long and 1x short that is the long basket's mean rank minus the short basket's,
    from -1 to 1; e.g. size -0.3 means the book is tilted to smaller stocks."""
    rows = {}
    for t, w in weights.items():
        rows[t] = {f: float((w * r.loc[t].reindex(w.index)).sum()) if t in r.index else np.nan
                   for f, r in ranked.items()}
    return pd.DataFrame(rows).T.sort_index()


# ---- the pass gate ------------------------------------------------------------------------------------------------

GATE = [  # (metric, op, target, what it asks)
    ("ic_t", ">", 2.0, "is the ranking real? (rank IC t-stat over the whole run)"),
    ("oos_sharpe", ">", 0.5, "does it earn after costs out of sample?"),
    ("oos_abs_beta", "<", 0.2, "is the book market-neutral out of sample?"),
    ("oos_years", ">=", 3.0, "is the out-of-sample period long enough to judge?"),
]


def gate(metrics: dict, ls_ret: pd.Series, bench: pd.Series | None, oos_start: str | None) -> dict:
    """The checklist a factor long/short must pass before it is worth paper trading. A reading aid next to the
    study's kill criteria (which decide); every number is computed from this run's own daily returns."""
    vals = {"ic_t": metrics.get("ic_t")}
    oos = ls_ret[ls_ret.index >= pd.Timestamp(oos_start)] if oos_start else ls_ret.iloc[0:0]
    if len(oos) > 20:
        sd = oos.std()
        vals["oos_sharpe"] = float(oos.mean() / sd * np.sqrt(252)) if sd else None
        b = beta(oos, bench.reindex(oos.index)) if bench is not None else None
        vals["oos_abs_beta"] = abs(b) if b is not None else None
        vals["oos_years"] = len(oos) / 252
    ops = {">": lambda a, b: a > b, "<": lambda a, b: a < b, ">=": lambda a, b: a >= b}
    checks = []
    for m, op, target, about in GATE:
        v = vals.get(m)
        checks.append({"check": f"{m} {op} {target}", "metric": m, "op": op, "target": target, "value": v,
                       "pass": v is not None and ops[op](v, target), "about": about})
    return {"pass": all(c["pass"] for c in checks), "checks": checks,
            "note": None if oos_start else "no oos_start: the out-of-sample checks cannot pass"}


def beta(ret: pd.Series, bench: pd.Series) -> float | None:
    both = pd.concat([ret, bench], axis=1).dropna()
    if len(both) < 20 or both.iloc[:, 1].var() == 0:
        return None
    return float(both.cov().iloc[0, 1] / both.iloc[:, 1].var())


def annualized(ret: pd.Series, per_year: float = 252) -> float | None:
    ret = ret.dropna()
    if ret.empty:
        return None
    return float((1 + ret).prod() ** (per_year / len(ret)) - 1)
