"""Layer 4's optimizer: at each rebalance, the weights that best trade off the score against risk and trading, under
the limits a long/short desk runs with. cvxpy in qlib's environment; imported lazily.

    maximize   alpha . w  -  risk_aversion * risk(w)  -  turnover_penalty * |w - w_prev|_1   (in alpha units per unit of equity traded)
    subject to sum(w) = 0 (dollar-neutral), sum|w| <= gross, |w_i| <= max_weight,
               |beta . w| <= max_beta, |sum of w in each sector| <= max_sector

alpha: the score that date, z-scored across the eligible stocks. risk(w): the annual variance of the portfolio's
return under the risk model (riskmodel.py; `risk_model`): `sample` (default) estimates it from the last `lookback`
days, shrunk halfway toward each stock's own variance (a stable estimate for hundreds of stocks from one year of
data); `toraniko` from a Barra-style factor model. beta: each stock's beta to the benchmark over the same days.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# risk_aversion 200 (was 10): chosen 2026-12-25 from a sweep (ep + size, sector-demeaned, 2011-2026; risk_aversion 10 /
# 50 / 200 x max_weight 2% / 4%) on diversification, not Sharpe (the sweep spans holdout years): at 200 the book holds
# ~150 names instead of ~108, volatility falls from 7.6% to 5.0% and the beta limit binds 6% of months instead of 44%.
# Gross and the per-name limit bind every month at any setting: a linear alpha always wants full exposure.
DEFAULTS = {"risk_aversion": 200.0, "turnover_penalty": 0.2, "gross": 2.0, "max_weight": 0.02, "max_beta": 0.05,
            "max_sector": 0.05, "lookback": 252, "shrink": 0.5, "risk_model": "sample"}


def optimize(alpha: pd.Series, rets: pd.DataFrame, bench: pd.Series | None, sector: pd.Series | None,
             prev: pd.Series | None, opts: dict, risk=None) -> tuple[pd.Series | None, dict]:
    """(weights, a report of the constraints and the solve). rets: daily returns of the candidates, last `lookback`
    days, columns = alpha's index. risk: a riskmodel.Risk for alpha's index (None: the sample model). Returns
    (None, report) when the problem cannot be solved."""
    import cvxpy as cp

    o = {**DEFAULTS, **(opts or {})}
    names = list(alpha.index)
    r = rets[names].fillna(0.0)
    if len(r) < 60 or len(names) < 20:
        return None, {"status": "too little data"}
    a = ((alpha - alpha.mean()) / (alpha.std() or 1.0)).to_numpy()
    if risk is None:
        try:
            from . import riskmodel  # imported as a package (tests)
        except ImportError:
            import riskmodel  # the worker script: its folder is on sys.path
        risk = riskmodel.sample(names, r, None, o)
    w = cp.Variable(len(names))
    # annual variance of the portfolio's return (x 252), so it is on the scale of the z-scored alpha
    var_w = risk.cvx(w)
    wp = prev.reindex(names).fillna(0.0).to_numpy() if prev is not None else np.zeros(len(names))
    cons = [cp.sum(w) == 0, cp.norm1(w) <= o["gross"], cp.abs(w) <= o["max_weight"]]
    b = None
    if bench is not None:
        bb = bench.reindex(r.index).fillna(0.0).to_numpy()
        bv = bb.var()
        if bv > 0:
            b = ((r.to_numpy() - r.to_numpy().mean(axis=0)).T @ (bb - bb.mean()) / len(bb)) / bv
            cons.append(cp.abs(b @ w) <= o["max_beta"])
    sec = sector.reindex(names) if sector is not None else None
    if sec is not None:
        for code in sec.dropna().unique():
            mask = (sec == code).to_numpy().astype(float)
            cons.append(cp.abs(mask @ w) <= o["max_sector"])
    obj = cp.Maximize(a @ w - o["risk_aversion"] * var_w - o["turnover_penalty"] * cp.norm1(w - wp))
    prob = cp.Problem(obj, cons)
    try:
        prob.solve(solver=cp.CLARABEL)
    except Exception as exc:  # noqa: BLE001 - reported, the caller falls back
        return None, {"status": f"solver error: {exc}"}
    if w.value is None or prob.status not in ("optimal", "optimal_inaccurate"):
        return None, {"status": prob.status}
    x = pd.Series(np.where(np.abs(w.value) < 1e-5, 0.0, w.value), index=names)
    x = x[x != 0]
    rep = {"status": prob.status, "risk_model": risk.model, "forecast_vol": float(np.sqrt(max(risk.var(x), 0.0))), "names": int(len(x)), "gross": float(x.abs().sum()), "net": float(x.sum()),
           "max_weight": float(x.abs().max()) if len(x) else 0.0,
           "beta": float(b @ w.value) if b is not None else None,
           "max_sector_net": float(max((abs(x[sec.reindex(x.index) == c].sum()) for c in sec.dropna().unique()), default=0.0))
           if sec is not None else None}
    # which limits were hit (binding): within 1% of the bound
    rep["binding"] = [n for n, hit in (("gross", rep["gross"] >= o["gross"] * 0.99),
                                       ("max_weight", rep["max_weight"] >= o["max_weight"] * 0.99),
                                       ("max_beta", rep["beta"] is not None and abs(rep["beta"]) >= o["max_beta"] * 0.99),
                                       ("max_sector", rep["max_sector_net"] is not None and rep["max_sector_net"] >= o["max_sector"] * 0.99))
                      if hit]
    return x, rep
