"""Factor attribution: what known factors explain a book's daily return, and what is left (alpha).

Time-series OLS of the long/short book's daily return on a factor set's returns (the `us_factors` dataset: Fama-French,
AQR, JKP), with Newey-West t-stats (5 lags). The book is dollar-neutral and earns no cash interest, so its return is
already an excess return and is regressed as it is. pandas/numpy only (runs in qlib's environment).
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def newey_west(X: np.ndarray, e: np.ndarray, lags: int = 5) -> np.ndarray:
    """HAC covariance of OLS coefficients (Bartlett weights)."""
    n = len(e)
    xe = X * e[:, None]
    S = xe.T @ xe
    for lag in range(1, min(lags, n - 1) + 1):
        g = xe[lag:].T @ xe[:-lag]
        S += (1 - lag / (lags + 1)) * (g + g.T)
    inv = np.linalg.pinv(X.T @ X)
    return inv @ S @ inv


def attribute(ret: pd.Series, fac: pd.DataFrame, columns: list[str], per_year: int = 252, lags: int = 5,
              min_days: int = 120) -> dict | None:
    """{period, days, alpha_ann, alpha_t, r2, resid_vol_ann, info_ratio, betas {factor: {beta, t, contrib_ann}}}:
    contrib_ann = beta x the factor's mean daily return x per_year (how much of the book's return that factor
    explains). None with fewer than `min_days` days where both are known."""
    df = pd.concat([ret.rename("__y"), fac.reindex(columns=columns)], axis=1, join="inner").dropna()
    if len(df) < min_days:
        return None
    y = df["__y"].to_numpy()
    X = np.column_stack([np.ones(len(df)), df[columns].to_numpy()])
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ b
    se = np.sqrt(np.clip(np.diag(newey_west(X, e, lags)), 0, None))
    t = np.divide(b, se, out=np.full_like(b, np.nan), where=se > 0)
    ss = float(((y - y.mean()) ** 2).sum())
    resid_vol = float(e.std(ddof=X.shape[1]) * np.sqrt(per_year))
    means = df[columns].mean().to_numpy()
    return {"period": [str(df.index[0].date()), str(df.index[-1].date())], "days": int(len(df)),
            "alpha_ann": float(b[0] * per_year), "alpha_t": float(t[0]),
            "r2": float(1 - (e ** 2).sum() / ss) if ss > 0 else None, "resid_vol_ann": resid_vol,
            "info_ratio": float(b[0] * per_year / resid_vol) if resid_vol > 0 else None,
            "betas": {c: {"beta": float(b[i + 1]), "t": float(t[i + 1]), "contrib_ann": float(b[i + 1] * means[i] * per_year)}
                      for i, c in enumerate(columns)}}


def summary_line(name: str, a: dict) -> str:
    """One line for the run's notes."""
    top = sorted(a["betas"].items(), key=lambda kv: -abs(kv[1]["t"]) if kv[1]["t"] == kv[1]["t"] else 0)[:3]
    return (f"attribution {name} ({a['period'][0]} to {a['period'][1]}): alpha {a['alpha_ann']:+.1%} a year "
            f"(t {a['alpha_t']:.1f}), R2 {a['r2']:.2f}; largest loadings "
            + ", ".join(f"{f} {v['beta']:+.2f} (t {v['t']:.1f})" for f, v in top))
