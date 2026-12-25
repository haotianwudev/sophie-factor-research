"""Layer 2's learned model: LightGBM on the factors' ranks, retrained year by year (walk-forward). Runs in qlib's
environment (lightgbm is there); imported lazily so the rest of the worker, and the tests, work without it.

For each test year Y: train on the signal dates of the `train_years` years before Y whose forward window ended
before Y's first signal date (a purge: no training label overlaps the test year), with the features = each
factor's signed rank that date and the label = the stock's cross-sectional rank of its next window's return. Then
score every signal date of Y. Years before the first full training window get no score, so every score the
backtest trades is out of sample by construction.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

PARAMS = {"n_estimators": 300, "learning_rate": 0.03, "num_leaves": 15, "min_child_samples": 300,
          "subsample": 0.8, "subsample_freq": 1, "colsample_bytree": 0.8, "reg_lambda": 5.0, "verbose": -1}


def _stack(feats: dict[str, pd.DataFrame], dates) -> pd.DataFrame:
    cols = {f: feats[f].loc[dates].stack(future_stack=True) for f in feats}
    return pd.DataFrame(cols)


def lgbm_walk_forward(feats: dict[str, pd.DataFrame], fwd: pd.DataFrame, windows: list[tuple], train_years: int = 5,
                      seed: int = 0, params: dict | None = None) -> tuple[pd.DataFrame, dict, list[dict]]:
    """(score frame on the signal dates, mean feature importance, one row per retrain)."""
    import lightgbm as lgb

    ends = {t: d1 for t, _, d1 in windows}
    dates = pd.DatetimeIndex(sorted(t for t in ends if t in fwd.index))
    years = sorted({d.year for d in dates})
    label = fwd.rank(axis=1, pct=True) - 0.5
    score = pd.DataFrame(np.nan, index=feats[next(iter(feats))].index, columns=feats[next(iter(feats))].columns)
    importance, fits = {f: 0.0 for f in feats}, []
    for y in years[train_years:]:
        test = [d for d in dates if d.year == y]
        if not test:
            continue
        first = test[0]
        train = [d for d in dates if y - train_years <= d.year < y and ends[d] < first]
        if len(train) < 12:
            continue
        x = _stack(feats, train)
        yv = label.loc[train].stack(future_stack=True).reindex(x.index)
        ok = yv.notna() & x.notna().any(axis=1)
        model = lgb.LGBMRegressor(random_state=seed, **{**PARAMS, **(params or {})})
        model.fit(x[ok], yv[ok])
        xt = _stack(feats, test)
        keep = xt.notna().any(axis=1)
        pred = pd.Series(model.predict(xt[keep]), index=xt.index[keep]).unstack()
        score.loc[pred.index, pred.columns] = pred
        imp = dict(zip(feats, model.booster_.feature_importance(importance_type="gain")))
        total = sum(imp.values()) or 1.0
        for f in feats:
            importance[f] += imp[f] / total
        fits.append({"test_year": y, "train_from": str(train[0].date()), "train_to": str(train[-1].date()),
                     "rows": int(ok.sum())})
    n = len(fits) or 1
    return score, {f: v / n for f, v in importance.items()}, fits
