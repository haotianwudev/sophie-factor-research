"""The qlib_ls layers offline: ranking, the composite, timing, the long/short simulation, the research statistics,
the worker's outputs (qlib's loader swapped for synthetic data) and the spec checks."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from sophie_factor_research.ls import engine as ls_engine
from sophie_factor_research.ls.report import format_report
from sophie_factor_research.ls.worker import lsmath
from sophie_factor_research.ls.worker.factors import FACTORS

WORKER_MAIN = Path(ls_engine.WORKER)


def _market(n_stocks=50, n_days=300, seed=0, skill=0.002):
    """Prices where a known signal predicts next month's return: stock i drifts by skill * signal_i."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2020-01-01", periods=n_days)
    syms = [f"S{i:02d}" for i in range(n_stocks)]
    signal = pd.DataFrame(np.tile(np.linspace(-1, 1, n_stocks), (n_days, 1)), index=dates, columns=syms)
    rets = rng.normal(0, 0.01, (n_days, n_stocks)) + skill * signal.values
    close = pd.DataFrame(100 * np.cumprod(1 + rets, axis=0), index=dates, columns=syms)
    return close, signal


def test_clip_rank_and_composite():
    raw = pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, np.nan], "c": [100.0, 1.0]})
    r = lsmath.clip_rank(raw)
    assert r.max().max() <= 0.5 and r.min().min() > -0.5 and np.isnan(r.loc[1, "b"])
    assert r.loc[0, "c"] == r.loc[0].max()
    ranked = {"x": r, "y": -r}
    comp = lsmath.composite(ranked, {"x": 1, "y": -1})  # y flipped back: same as x
    assert comp.loc[0].equals(r.loc[0])
    one = lsmath.composite({"x": r, "y": r.where(r < -1)}, {"x": 1, "y": 1}, min_share=1.0)
    assert one.isna().all().all()  # y is all NaN, and both factors are required


def test_rebalance_and_windows_trade_after_the_signal():
    dates = pd.bdate_range("2021-01-01", "2021-04-30")
    rebal = lsmath.rebalance_dates(dates, "M")
    assert list(rebal.strftime("%m-%d")) == ["01-29", "02-26", "03-31", "04-30"]
    w = lsmath.trade_windows(dates, rebal, lag=1)
    t, d0, d1 = w[0]
    assert d0 == pd.Timestamp("2021-02-01") and d1 == pd.Timestamp("2021-03-01") and t < d0
    assert w[-1][2] == dates[-1]


def test_long_short_earns_a_real_signal_and_nothing_from_the_market():
    close, signal = _market()
    eligible = pd.DataFrame(True, index=close.index, columns=close.columns)
    w = lsmath.trade_windows(close.index, lsmath.rebalance_dates(close.index), lag=1)
    daily, periods = lsmath.long_short(close, signal, eligible, w, quantile=0.2, cost_bps=0, borrow_bps=0)
    assert daily["equity"].iloc[-1] > 1_000_000 * 1.05  # the spread drift compounds
    assert (periods["n_long"] == 10).all() and periods["turnover"].iloc[0] == pytest.approx(2.0)
    # a market move every stock shares is hedged away: no skill, a large common random shock
    flat, _ = _market(skill=0.0)
    shock = pd.Series(np.random.default_rng(7).normal(0, 0.02, len(flat)), index=flat.index)
    shocked = flat.mul((1 + shock).cumprod(), axis=0)
    d2, _ = lsmath.long_short(shocked, signal, eligible, w, cost_bps=0, borrow_bps=0)
    assert abs(lsmath.beta(d2["ls_ret"], shock)) < 0.1
    # costs and borrow only take away
    d3, p3 = lsmath.long_short(close, signal, eligible, w, cost_bps=10, borrow_bps=100)
    assert d3["equity"].iloc[-1] < daily["equity"].iloc[-1] and d3["cost"].sum() > 0 and d3["borrow"].sum() > 0
    assert p3["turnover"].iloc[1:].max() < 0.5  # the same names every month: only drift is traded
    # ineligible stocks are never held
    only_half = eligible.copy()
    only_half.iloc[:, :25] = False
    _, p4 = lsmath.long_short(close, signal, only_half, w, cost_bps=0, borrow_bps=0)
    assert (p4["n_long"] == 5).all()


def test_research_statistics_see_the_signal():
    close, signal = _market(skill=0.004)
    rebal = lsmath.rebalance_dates(close.index)
    w = lsmath.trade_windows(close.index, rebal, 1)
    fwd = lsmath.window_returns(close, w)
    ic = lsmath.rank_ic(signal, fwd)
    assert ic.mean() > 0.5
    s = lsmath.ic_summary(ic, 12)
    assert s["ic_hit"] == 1.0 and s["ic_periods"] == len(ic)
    q = lsmath.quantile_returns(signal, fwd)
    means = q.mean()
    assert list(q.columns) == ["Q1", "Q2", "Q3", "Q4", "Q5"] and means.is_monotonic_increasing
    assert lsmath.rank_autocorr(signal, list(rebal)) == pytest.approx(1.0)
    noise = pd.DataFrame(np.random.default_rng(1).normal(size=close.shape), index=close.index, columns=close.columns)
    corr = lsmath.factor_correlation({"a": signal.rank(axis=1), "b": noise.rank(axis=1)}, list(rebal))
    assert abs(corr.loc["a", "b"]) < 0.3 and corr.loc["a", "a"] == 1.0
    h = lsmath.horizon_returns(close, rebal[:2], 5, lag=1)
    t0 = rebal[0]
    i = close.index.get_loc(t0)
    assert h.loc[t0, "S00"] == pytest.approx(close.iloc[i + 6]["S00"] / close.iloc[i + 1]["S00"] - 1)


def _worker_module(monkeypatch, close, signal):
    spec = importlib.util.spec_from_file_location("ls_worker_main", WORKER_MAIN)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    eligible = pd.DataFrame(True, index=close.index, columns=close.columns)
    eligible["SPY"] = False
    close = close.assign(SPY=100 * (1 + close.pct_change().mean(axis=1).fillna(0)).cumprod())  # equal weight
    ranked = {"mom_12_1": lsmath.clip_rank(signal.reindex(columns=close.columns).where(eligible))}
    bench = close["SPY"].pct_change()
    monkeypatch.setattr(mod, "load", lambda job: (close, ranked, {"mom_12_1": 1}, eligible, bench))
    return mod


def test_worker_backtest_and_report_outputs(tmp_path, monkeypatch):
    close, signal = _market(n_days=400, skill=0.003)
    mod = _worker_module(monkeypatch, close, signal)
    job = {"factors": ["mom_12_1"], "benchmark": "SPY", "market": "sp500", "start": "2020-01-01", "end": "2021-07-01",
           "rebalance": "M", "lag": 1, "quantile": 0.2, "cost_bps": 5, "borrow_bps": 50}
    mod.run_backtest(job, tmp_path)
    res = json.loads((tmp_path / "result.json").read_text())
    m = res["metrics"]
    assert m["ic_mean"] > 0.3 and m["q5_minus_q1"] > 0 and m["long_leg_ann"] > m["short_leg_ann"]
    assert abs(m["beta"]) < 0.2 and m["factor_rank_ic"]["mom_12_1"] > 0.3 and m["rebalances"] > 10
    daily = pd.read_csv(tmp_path / "report.csv", index_col=0)
    assert {"equity", "ls_ret", "long_ret", "short_ret", "cost", "borrow", "bench"} <= set(daily.columns)
    assert any("dollar-neutral" in n for n in res["notes"])
    mod.run_report({**job, "horizons": [1, 21]}, tmp_path)
    rep = json.loads((tmp_path / "report.json").read_text())
    assert set(rep["factors"]) == {"mom_12_1", "composite"} and rep["factors"]["mom_12_1"]["ic_mean"] > 0.3
    rep["id"], rep["warnings"] = "abc", ["survivors only"]
    text = format_report(rep)
    assert "| mom_12_1 |" in text and "IC 21d" in text and "Next:" in text and "survivors only" in text


def _qlib_root(tmp_path, fields=("open", "close", "volume", "factor", "change", "sector")):
    root = tmp_path / "q"
    (root / "instruments").mkdir(parents=True)
    (root / "instruments" / "sp500.txt").write_text("AAA\t2020-01-01\t2021-01-01\n")
    (root / "features" / "spy").mkdir(parents=True)
    (root / "sophie_build.json").write_text(json.dumps({"fields": list(fields), "missing": {"sp500": 3}}))
    return root


def test_check_params(tmp_path):
    root = _qlib_root(tmp_path)
    errors, warns = ls_engine.check_params({"factors": ["mom_12_1", "bm", "nope"], "lag": 0, "quantile": 0.7,
                                            "rebalance": "D", "extra": 1}, root, "2020-01-01", "2021-01-01")
    text = " ".join(errors)
    for bit in ("unknown factor 'nope'", "bm needs fields", "lag must be", "quantile", "rebalance", "unknown params"):
        assert bit in text
    assert any("survivors only" in w for w in warns)
    ok, _ = ls_engine.check_params({}, root, "2020-01-01", "2021-01-01")
    assert ok == []
    assert ls_engine.check_params({"market": "x"}, root, "2020-01-01", "2021-01-01")[0][0].startswith("no market")


def test_every_factor_has_what_the_engine_needs():
    for name, f in FACTORS.items():
        assert f["sign"] in (1, -1) and f["expr"] and f["needs"] and f["about"], name
