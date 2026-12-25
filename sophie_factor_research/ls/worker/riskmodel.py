"""Layer 4's risk models: how the optimizer measures a book's variance, and the bias check that grades a model.

A registry (RISK_MODELS): each entry builds, at one rebalance, a `Risk` for the candidate stocks, which gives the
annual variance of a weight vector both as a cvxpy expression (for the optimizer) and as a number (for the check).

- `sample` (the default, the in-house model): the sample covariance of the last `lookback` days, shrunk `shrink`
  of the way toward each stock's own variance.
- one per external factor set (`capm`, `ff3`, `ff5_mom`, `aqr`, `jkp_themes`; factors.py:FACTOR_SETS): a
  time-series factor model: each stock's betas to the set's daily factor returns (the `us_factors` dataset:
  Fama-French, AQR, JKP) over `lookback` days, covariance B F B' + D.
- `toraniko`: a Barra-style factor model estimated by toraniko (github.com/0xfdf/toraniko) from our own panel:
  each day a cross-sectional regression of returns on market + sector + style exposures (weighted by the square root
  of market value, sectors summing to the market). Covariance = B F B' + D: B the exposures on the rebalance date, F
  the factor returns' covariance over the last `lookback` days, D each stock's residual variance over the same days.
  Styles: the folder's EXPOSURE_FACTORS (size, momentum, volatility, reversal, ep, bm), winsorized and z-scored each day.

Bias statistic (`bias`): for each rebalance, the held book's return over the holding window divided by the risk
model's forecast volatility for that window; the standard deviation of those ratios is ~1 for a calibrated model,
above 1 when it under-forecasts risk, below 1 when it over-forecasts.

Runs in qlib's environment; toraniko and polars are imported only when the toraniko model is asked for.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

INSTALL_HINT = ("toraniko is not installed in qlib's environment. Install it (it pins numpy 1.26, which qlib's numpy 2 "
                "does not need, so without its dependencies): uv pip install --python <SOPHIE_HOME>/quant/envs/qlib/"
                "Scripts/python.exe polars && uv pip install --python <same> --no-deps toraniko==1.1.1")


class Risk:
    """Annual variance of w (aligned to `names`): 252 * (|X' w|^2 + sum(d * w^2)), X a factor (or return) matrix."""

    def __init__(self, names: list, X: np.ndarray, d: np.ndarray, model: str):
        self.names, self.X, self.d, self.model = list(names), X, d, model

    def cvx(self, w):
        import cvxpy as cp

        return 252 * (cp.sum_squares(self.X.T @ w) + cp.sum(cp.multiply(self.d, cp.square(w))))

    def var(self, w: pd.Series) -> float:
        x = w.reindex(self.names).fillna(0.0).to_numpy()
        return float(252 * (np.sum((self.X.T @ x) ** 2) + np.sum(self.d * x ** 2)))


def sample(names: list, hist: pd.DataFrame, t, opts: dict, ctx: dict | None = None) -> Risk:
    """The in-house model; the same variance the optimizer has always used."""
    r = hist.reindex(columns=names).fillna(0.0)
    rc = (r - r.mean()).to_numpy()
    s = float(opts["shrink"])
    return Risk(names, np.sqrt((1 - s) / len(r)) * rc.T, s * r.var().to_numpy(), "sample")


# ---- toraniko -------------------------------------------------------------------------------------------------

def _zscore(raw: pd.DataFrame, member: pd.DataFrame, clip: float = 0.05) -> pd.DataFrame:
    """Each day, winsorize at `clip` / 1 - `clip` among members and z-score; non-members NaN."""
    x = raw.where(member)
    lo, hi = x.quantile(clip, axis=1), x.quantile(1 - clip, axis=1)
    x = x.clip(lo, hi, axis=0)
    return x.sub(x.mean(axis=1), axis=0).div(x.std(axis=1).replace(0, np.nan), axis=0)


def estimate(rets: pd.DataFrame, mcap: pd.DataFrame | None, sector: pd.DataFrame, styles: dict[str, pd.DataFrame],
             member: pd.DataFrame, min_names: int = 30) -> dict:
    """Daily factor returns and residuals with toraniko's estimator over every day of the panel. Returns
    {"factor_returns": days x factors, "residuals": days x stocks, "exposures": {style: z-scores}, "sector": codes,
    "sector_cols": {code: column}, "factors": names}.

    The day loop is ours: toraniko 1.1.1's `estimate_factor_returns` builds its residual table from per-day dicts and
    fails when the stocks change from day to day (index membership always does; polars "extra key in dict"), so each
    day goes straight to its estimator `toraniko.model._factor_returns` (returns winsorized as toraniko does)."""
    try:
        from toraniko.math import winsorize
        from toraniko.model import _factor_returns
    except ImportError as exc:
        raise SystemExit(INSTALL_HINT) from exc

    ok = member & rets.notna() & sector.reindex_like(member).notna()
    z = {n: _zscore(v.reindex_like(member), ok) for n, v in styles.items()}
    for v in z.values():
        ok &= v.notna()
    cap = mcap.reindex_like(member) if mcap is not None else None
    if cap is not None:
        ok &= cap.gt(0)
    ok = ok.loc[ok.sum(axis=1) >= min_names]
    if ok.empty:
        raise SystemExit("toraniko risk model: no day has enough stocks with returns, sectors and every style")
    sec = sector.reindex_like(member)
    codes = sorted(pd.unique(sec.where(ok).stack().dropna()))
    sec_cols = [f"sector_{int(c) if float(c).is_integer() else c}" for c in codes]
    style_names = sorted(z)
    R, S, C = rets.reindex_like(member).to_numpy(), sec.to_numpy(), cap.to_numpy() if cap is not None else None
    Z = np.stack([z[n].to_numpy() for n in style_names], axis=2)
    row = {d: i for i, d in enumerate(member.index)}
    fr, eps = np.full((len(ok), 1 + len(codes) + len(style_names)), np.nan), np.full((len(ok), member.shape[1]), np.nan)
    okv = ok.reindex(columns=member.columns).to_numpy()
    for k, d in enumerate(ok.index):
        i, m = row[d], okv[k]
        r = winsorize(R[i, m], 0.05)
        dummies = (S[i, m][:, None] == np.asarray(codes)[None, :]).astype(float)
        caps = C[i, m] if C is not None else np.ones(int(m.sum()))
        f, e = _factor_returns(r, caps, dummies, Z[i, m, :], True)
        fr[k], eps[k, m] = f, e
    factor_returns = pd.DataFrame(fr, index=ok.index, columns=["market"] + sec_cols + style_names)
    residuals = pd.DataFrame(eps, index=ok.index, columns=member.columns)
    return {"factor_returns": factor_returns, "residuals": residuals, "exposures": z, "sector": sector,
            "sector_cols": dict(zip(codes, sec_cols)), "factors": list(factor_returns.columns)}


def toraniko(names: list, hist: pd.DataFrame, t, opts: dict, ctx: dict) -> Risk:
    """B F B' + D at rebalance t from the estimate in ctx["toraniko"] (built once per run)."""
    est = ctx["toraniko"]
    fr = est["factor_returns"].loc[:t].iloc[-int(opts["lookback"]):]
    B = pd.DataFrame(0.0, index=names, columns=est["factors"])
    B["market"] = 1.0
    sec = est["sector"].loc[:t].iloc[-1].reindex(names) if len(est["sector"].loc[:t]) else pd.Series(index=names, dtype=float)
    for code, col in est["sector_cols"].items():
        B.loc[(sec == code).to_numpy(), col] = 1.0
    for n, z in est["exposures"].items():
        row = z.loc[:t]
        B[n] = row.iloc[-1].reindex(names).fillna(0.0).to_numpy() if len(row) else 0.0  # no score: the average exposure
    F = np.cov(fr[est["factors"]].fillna(0.0).to_numpy(), rowvar=False)
    vals, vecs = np.linalg.eigh((F + F.T) / 2)
    L = vecs * np.sqrt(np.clip(vals, 0.0, None))  # F = L L'
    res = est["residuals"].loc[:t].iloc[-int(opts["lookback"]):].reindex(columns=names)
    d = res.var().where(res.count() >= 60)
    d = d.fillna(d.median() if d.notna().any() else float(np.nanmean(hist.reindex(columns=names).var()))).to_numpy()
    return Risk(names, B.to_numpy() @ L, d, "toraniko")


def timeseries(names: list, hist: pd.DataFrame, t, opts: dict, ctx: dict, columns: list[str], label: str) -> Risk:
    """A time-series factor model on external factor returns (ctx["factor_returns"], the `us_factors` dataset):
    each stock's betas from regressing its last `lookback` days of returns on the factors (with an intercept),
    F the factors' covariance over the same days, D each stock's residual variance. Days without factor data are
    left out; with under 60 such days it falls back to the sample model (labelled so in the run's report)."""
    fac = ctx["factor_returns"].reindex(columns=columns).reindex(hist.index).dropna()
    if len(fac) < 60:
        rk = sample(names, hist, t, opts)
        rk.model = f"sample (no {label} data)"
        return rk
    R = hist.loc[fac.index].reindex(columns=names)
    enough = (R.notna().sum() >= 60).to_numpy()
    X = np.column_stack([np.ones(len(fac)), fac.to_numpy()])
    Y = R.fillna(0.0).to_numpy()
    coef, *_ = np.linalg.lstsq(X, Y, rcond=None)
    resid = Y - X @ coef
    B = coef[1:].T  # stocks x factors
    d = resid.var(axis=0, ddof=X.shape[1])
    if (~enough).any() and enough.any():  # a short history: the typical stock's betas and residual risk
        B[~enough] = np.median(B[enough], axis=0)
        d[~enough] = np.median(d[enough])
    F = np.atleast_2d(np.cov(fac.to_numpy(), rowvar=False))
    vals, vecs = np.linalg.eigh((F + F.T) / 2)
    L = vecs * np.sqrt(np.clip(vals, 0.0, None))
    return Risk(names, B @ L, d, label)


def _factor_set_model(name: str, columns: list[str]):
    def model(names, hist, t, opts, ctx):
        return timeseries(names, hist, t, opts, ctx, columns, name)
    model.__doc__ = f"time-series factor model on the {name} factor set"
    return model


try:
    from .factors import FACTOR_SETS  # imported as a package (tests)
except ImportError:
    from factors import FACTOR_SETS  # the worker script

RISK_MODELS = {"sample": sample, "toraniko": toraniko,
               **{n: _factor_set_model(n, fs["columns"]) for n, fs in FACTOR_SETS.items()}}
# the models that need the us_factors dataset
EXTERNAL = set(FACTOR_SETS)


def bias(held: dict, fwd: pd.DataFrame, forecasts: dict, days: dict) -> dict | None:
    """The bias statistic of one model: held {t: weights}, fwd window returns (index t), forecasts {t: annual
    variance of the held book}, days {t: trading days held}. None with fewer than 12 rebalances."""
    z, vols = [], []
    for t, w in held.items():
        v = forecasts.get(t)
        if t not in fwd.index or not v or v <= 0:
            continue
        r = float((w * fwd.loc[t].reindex(w.index).fillna(0.0)).sum())
        z.append(r / np.sqrt(v * days.get(t, 21) / 252))
        vols.append(np.sqrt(v))
    if len(z) < 12:
        return None
    z = np.asarray(z)
    n = len(z)
    return {"bias": float(z.std(ddof=1)), "rebalances": n,
            "band_95": [round(1 - np.sqrt(2 / n), 3), round(1 + np.sqrt(2 / n), 3)],
            "forecast_vol_ann": float(np.mean(vols))}
