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


def long_short(close: pd.DataFrame, score: pd.DataFrame, eligible: pd.DataFrame, windows: list[tuple],
               quantile: float = 0.2, cost_bps: float = 5.0, borrow_bps: float = 50.0,
               capital: float = 1_000_000.0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Dollar-neutral quantile long/short: at each signal date t, long the top `quantile` of eligible stocks by
    score and short the bottom, equal weight, 1x equity each side (gross 2x); trade at d0, hold to d1 with the
    positions drifting. Costs: `cost_bps` per side of every dollar traded; borrow: `borrow_bps` a year on the
    short leg's value. A missing price inside a window counts as no move (the stock left the data).

    Returns (daily, periods): daily = equity, ls_ret, long_ret, short_ret, cost, borrow; periods = per signal
    date: n_long, n_short, turnover (as a share of equity, both legs), long_ret, short_ret."""
    r = close.pct_change(fill_method=None).fillna(0.0)
    equity = capital
    daily, periods = [], []
    prev_long = prev_short = None  # {symbol: weight of equity at the end of the last window}
    for t, d0, d1 in windows:
        s = score.loc[t].where(eligible.loc[t].fillna(False).astype(bool)).dropna() if t in score.index else pd.Series(dtype=float)
        s = s[close.loc[d0, s.index].notna()]
        k = int(np.floor(len(s) * quantile))
        if k < 1:
            continue
        ranked = s.sort_values()
        longs, shorts = list(ranked.index[-k:]), list(ranked.index[:k])
        target_l = dict.fromkeys(longs, 1.0 / k)
        target_s = dict.fromkeys(shorts, 1.0 / k)
        turnover = _turnover(prev_long, target_l) + _turnover(prev_short, target_s)
        cost = equity * turnover * cost_bps / 1e4
        equity -= cost
        days = r.loc[(r.index > d0) & (r.index <= d1)]
        growth_l = (1 + days[longs]).cumprod()
        growth_s = (1 + days[shorts]).cumprod()
        vl, vs = growth_l.mean(axis=1), growth_s.mean(axis=1)  # each leg's value per 1 of starting exposure
        e0 = equity
        prev_vl, prev_vs, borrow_total = 1.0, 1.0, 0.0
        first = True
        for d in days.index:
            borrow = e0 * prev_vs * borrow_bps / 1e4 / 252
            borrow_total += borrow
            new_equity = e0 * (1 + (vl[d] - 1) - (vs[d] - 1)) - borrow_total
            daily.append({"date": d, "equity": new_equity, "ls_ret": new_equity / equity - 1,
                          "long_ret": vl[d] / prev_vl - 1, "short_ret": vs[d] / prev_vs - 1,
                          "cost": cost if first else 0.0, "borrow": borrow})
            equity, prev_vl, prev_vs, first = new_equity, vl[d], vs[d], False
        # weights at d1 as shares of equity, for the next window's turnover
        if len(days):
            prev_long = {sym: e0 / equity * growth_l[sym].iloc[-1] / k for sym in longs}
            prev_short = {sym: e0 / equity * growth_s[sym].iloc[-1] / k for sym in shorts}
        periods.append({"date": t, "trade_date": d0, "n_long": k, "n_short": k, "turnover": turnover,
                        "long_ret": float(vl.iloc[-1] - 1) if len(days) else 0.0,
                        "short_ret": float(vs.iloc[-1] - 1) if len(days) else 0.0})
    return pd.DataFrame(daily).set_index("date"), pd.DataFrame(periods).set_index("date") if periods else pd.DataFrame()


def _turnover(prev: dict | None, target: dict) -> float:
    if prev is None:
        return float(sum(target.values()))
    names = set(prev) | set(target)
    return float(sum(abs(target.get(n, 0.0) - prev.get(n, 0.0)) for n in names))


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
