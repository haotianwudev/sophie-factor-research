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
    member = pd.DataFrame(True, index=close.index, columns=close.columns)
    close = close.assign(SPY=100 * (1 + close.pct_change().mean(axis=1).fillna(0)).cumprod())  # equal weight
    member["SPY"] = False
    sector = pd.DataFrame({c: float(i % 4 + 1) for i, c in enumerate(close.columns)}, index=close.index)
    data = {"close": close, "bench": close["SPY"].pct_change(), "member": member,
            "factors": {"mom_12_1": signal.reindex(columns=close.columns)},
            "filters": {"min_price": close.copy(), "min_dollar_vol": close * 1e6, "min_history": close * 0 + 300},
            "sector": sector}
    monkeypatch.setattr(mod, "load", lambda job: data)
    return mod


def test_worker_backtest_and_report_outputs(tmp_path, monkeypatch):
    close, signal = _market(n_days=400, skill=0.003)
    mod = _worker_module(monkeypatch, close, signal)
    job = {"factors": ["mom_12_1"], "benchmark": "SPY", "market": "sp500", "start": "2020-01-01", "end": "2021-07-01",
           "rebalance": "M", "lag": 1, "quantile": 0.2, "cost_bps": 5, "borrow_bps": 50, "oos_start": "2021-01-01"}
    mod.run_backtest(job, tmp_path)
    res = json.loads((tmp_path / "result.json").read_text())
    m = res["metrics"]
    assert m["ic_mean"] > 0.3 and m["q5_minus_q1"] > 0 and m["long_leg_ann"] > m["short_leg_ann"]
    assert abs(m["beta"]) < 0.2 and m["factor_rank_ic"]["mom_12_1"] > 0.3 and m["rebalances"] > 10
    daily = pd.read_csv(tmp_path / "report.csv", index_col=0)
    assert {"equity", "ls_ret", "long_ret", "short_ret", "cost", "borrow", "bench"} <= set(daily.columns)
    assert any("dollar-neutral" in n for n in res["notes"])
    assert m["eligible_avg"] == pytest.approx(50) and set(m["filter_excluded_avg"]) == {"min_price", "min_dollar_vol", "min_history", "has_sector"}
    assert [c["check"] for c in m["gate"]["checks"]][1] == "oos_sharpe > 0.5" and m["model"] == "composite"
    # the same, sector-neutral and with a filter that removes half the stocks (price under 100 at the start)
    mod.run_backtest({**job, "sector_neutral": True, "neutralize": "sector", "filters": {"min_price": 100.0}}, tmp_path)
    m2 = json.loads((tmp_path / "result.json").read_text())["metrics"]
    assert m2["eligible_avg"] < 50 and m2["filter_excluded_avg"]["min_price"] > 0 and m2["sector_neutral"]
    per = pd.read_csv(tmp_path / "periods.csv")
    assert (per["net"].abs() < 1e-9).all()  # dollar-neutral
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


def test_quantile_weights_sector_neutral_and_simulate_any_weights():
    score = pd.Series(np.arange(12, dtype=float), index=[f"S{i}" for i in range(12)])
    w = lsmath.quantile_weights(score, 0.25)
    assert w.sum() == pytest.approx(0) and w.abs().sum() == pytest.approx(2) and w["S11"] > 0 and w["S0"] < 0
    sector = pd.Series([1] * 6 + [2] * 6, index=score.index)  # sector 2 has every high score
    ws = lsmath.quantile_weights(score, 0.34, sector)
    assert ws[sector[ws.index] == 1].sum() == pytest.approx(0) and ws[sector[ws.index] == 2].sum() == pytest.approx(0)
    close, _ = _market(n_stocks=4, n_days=60, skill=0.0)
    flat = pd.DataFrame(100.0, index=close.index, columns=close.columns)
    windows = lsmath.trade_windows(flat.index, lsmath.rebalance_dates(flat.index), 1)
    fixed = pd.Series({"S00": 0.5, "S01": 0.5, "S02": -0.5, "S03": -0.5})
    daily, per = lsmath.simulate(flat, windows, lambda t, d0, prev: fixed, cost_bps=10, borrow_bps=0)
    assert per["turnover"].iloc[0] == pytest.approx(2.0) and per["turnover"].iloc[1:].max() == pytest.approx(0.0)
    assert daily["equity"].iloc[-1] == pytest.approx(1_000_000 * (1 - 2.0 * 10 / 1e4))  # one build cost, flat prices


def test_sector_demean_and_ic_weighted_use_only_the_past():
    ranked = pd.DataFrame({"A": [0.4, 0.1], "B": [0.2, 0.3], "C": [-0.3, -0.2]}, index=pd.to_datetime(["2020-01-31", "2020-02-28"]))
    sector = pd.DataFrame({"A": [1, 1], "B": [1, 1], "C": [2, 2]}, index=ranked.index)
    d = lsmath.sector_demean(ranked, sector)
    assert d.loc["2020-01-31", "A"] == pytest.approx(0.1) and d.loc["2020-01-31", "C"] == pytest.approx(0.0)
    close, signal = _market(n_days=500, skill=0.004)
    noise = pd.DataFrame(np.random.default_rng(3).normal(size=close.shape), index=close.index, columns=close.columns)
    windows = lsmath.trade_windows(close.index, lsmath.rebalance_dates(close.index), 1)
    dates = [t for t, _, _ in windows]
    ranked = {"good": lsmath.clip_rank(signal.loc[dates]), "noise": lsmath.clip_rank(noise.loc[dates])}
    fwd = lsmath.window_returns(close, windows)
    score, wts = lsmath.ic_weighted(ranked, {"good": 1, "noise": 1}, fwd, windows, lookback=36, min_periods=6)
    assert wts.iloc[0]["good"] == pytest.approx(0.5)  # nothing finished yet: equal weights
    assert wts.iloc[-1]["good"] > 0.8  # later the real factor carries the score
    # weights at date t use only windows that ended by t: changing the last window's returns leaves them alone
    fwd2 = fwd.copy()
    fwd2.iloc[-1] = -fwd2.iloc[-1]
    _, wts2 = lsmath.ic_weighted(ranked, {"good": 1, "noise": 1}, fwd2, windows, lookback=36, min_periods=6)
    pd.testing.assert_frame_equal(wts, wts2)


def test_gate():
    idx = pd.bdate_range("2018-01-01", periods=1300)  # over 3 years after the 2019 oos_start
    rng = np.random.default_rng(0)
    bench = pd.Series(rng.normal(0, 0.01, len(idx)), index=idx)
    good = pd.Series(rng.normal(0.001, 0.005, len(idx)), index=idx)
    g = lsmath.gate({"ic_t": 3.0}, good, bench, "2019-01-01")
    assert g["pass"] and all(c["pass"] for c in g["checks"])
    g2 = lsmath.gate({"ic_t": 3.0}, good + 0.8 * bench, bench, "2019-01-01")
    assert not g2["pass"] and not next(c for c in g2["checks"] if c["check"].startswith("oos_abs_beta"))["pass"]
    assert not lsmath.gate({"ic_t": 3.0}, good, bench, None)["pass"]


def test_check_params_for_step_5(tmp_path):
    root = _qlib_root(tmp_path, fields=("close", "factor", "volume"))  # no sector field
    errors, warns = ls_engine.check_params({"model": "nn", "builder": "magic", "neutralize": "industry",
                                            "filters": {"min_mcap": 1}, "optimizer": {"leverage": 3}},
                                           root, "2020-01-01", "2021-01-01")
    text = " ".join(errors)
    for bit in ("model must be", "builder must be", "neutralize must be", "unknown filters", "unknown optimizer", "lacks fields ['sector']"):
        assert bit in text, bit
    assert any("no oos_start" in w for w in warns)
    errors, _ = ls_engine.check_params({"model": "lgbm", "filters": {"has_sector": False}}, root, "2018-01-01", "2021-01-01")
    assert any("train_years" in e for e in errors)
    ok, _ = ls_engine.check_params({"filters": {"has_sector": False}}, root, "2018-01-01", "2021-01-01", oos_start="2020-01-01")
    assert ok == []


def test_lgbm_walk_forward_scores_only_after_training():
    pytest.importorskip("lightgbm")
    from sophie_factor_research.ls.worker import models

    close, signal = _market(n_days=2000, skill=0.004)
    windows = lsmath.trade_windows(close.index, lsmath.rebalance_dates(close.index), 1)
    dates = [t for t, _, _ in windows]
    feats = {"good": lsmath.clip_rank(signal.loc[dates])}
    fwd = lsmath.window_returns(close, windows)
    score, imp, fits = models.lgbm_walk_forward(feats, fwd, windows, train_years=3)
    first_test = fits[0]["test_year"]
    assert score[score.index.year < first_test].isna().all().all() and score[score.index.year >= first_test].notna().any().any()
    assert all(f["train_to"] < f"{f['test_year']}-01-01" for f in fits) and imp["good"] == pytest.approx(1.0)
    assert lsmath.rank_ic(score, fwd).dropna().mean() > 0.3


def test_optimizer_respects_its_limits():
    pytest.importorskip("cvxpy")
    from sophie_factor_research.ls.worker import optimizer

    rng = np.random.default_rng(0)
    n = 60
    names = [f"S{i:02d}" for i in range(n)]
    rets = pd.DataFrame(rng.normal(0, 0.01, (260, n)), columns=names)
    bench = pd.Series(rets.mean(axis=1))
    alpha = pd.Series(np.linspace(-1, 1, n), index=names)
    sector = pd.Series([i % 3 for i in range(n)], index=names, dtype=float)
    w, rep = optimizer.optimize(alpha, rets, bench, sector, None, {"max_weight": 0.05, "max_sector": 0.05})
    assert rep["status"].startswith("optimal") and abs(w.sum()) < 1e-4 and w.abs().sum() <= 2.0 + 1e-4
    assert w.abs().max() <= 0.05 + 1e-4 and rep["max_sector_net"] <= 0.05 + 1e-4 and abs(rep["beta"]) <= 0.05 + 1e-4
    assert w[alpha.index[-1]] > 0 and w[alpha.index[0]] < 0


def test_gate_uses_sophies_oos_sharpe():
    idx = pd.bdate_range("2018-01-01", periods=1300)
    rng = np.random.default_rng(1)
    rets = pd.Series(rng.normal(0.0008, 0.006, len(idx)), index=idx)
    equity = 1e6 * (1 + rets).cumprod()
    g = lsmath.gate({"ic_t": 3.0}, rets, None, "2019-01-01")
    from sophie_code.quant.runner import split_metrics

    ls_engine.rescore_gate(g, equity, "2019-01-01")
    oos = split_metrics(equity, None, "2019-01-01")[1]
    assert next(c for c in g["checks"] if c["metric"] == "oos_sharpe")["value"] == pytest.approx(oos["sharpe"])


def test_exposures_say_what_the_book_bets_on(tmp_path, monkeypatch):
    w = pd.Series({"A": 0.5, "B": 0.5, "C": -0.5, "D": -0.5})
    t = pd.Timestamp("2020-01-31")
    ranked = {"size": pd.DataFrame({"A": [-0.4], "B": [-0.3], "C": [0.3], "D": [0.4]}, index=[t])}
    ex = lsmath.exposures({t: w}, ranked)
    assert ex.loc[t, "size"] == pytest.approx(-0.7)  # longs small, shorts big: tilted to small stocks
    # a book on mom_12_1 whose picks are also the smallest stocks: the warning names the hidden bet
    close, signal = _market(n_days=400, skill=0.003)
    mod = _worker_module(monkeypatch, close, signal)
    data = mod.load(None)
    data["factors"]["size"] = -signal.reindex(columns=data["close"].columns)  # high momentum = small here
    job = {"factors": ["mom_12_1"], "exposure_factors": ["mom_12_1", "size"], "benchmark": "SPY", "market": "sp500",
           "start": "2020-01-01", "end": "2021-07-01", "rebalance": "M", "lag": 1, "quantile": 0.2, "cost_bps": 5,
           "borrow_bps": 50, "oos_start": "2021-01-01", "filters": {"has_sector": False}}
    mod.run_backtest(job, tmp_path)
    res = json.loads((tmp_path / "result.json").read_text())
    m = res["metrics"]
    assert m["exposures"]["mom_12_1"] > 0.5 and m["exposures"]["size"] < -0.5 and m["exposures_oos"]["size"] < -0.5
    assert (tmp_path / "exposures.csv").is_file() and any("what the book bets on" in n for n in res["notes"])
    # measuring size alone: the largest exposure is a factor the strategy does not use, so it is called out
    mod.run_backtest({**job, "exposure_factors": ["size"]}, tmp_path)
    warns = json.loads((tmp_path / "result.json").read_text())["warnings"]
    assert any("largest exposure is size" in w for w in warns)
    # measuring its own factor only: no such warning
    mod.run_backtest({**job, "exposure_factors": ["mom_12_1"]}, tmp_path)
    assert not any("largest exposure" in w for w in json.loads((tmp_path / "result.json").read_text())["warnings"])


def test_a_folder_without_sectors_runs_price_factors_only(tmp_path):
    """A downloaded qlib folder (China A-shares, say) has no $sector and no sophie_build.json."""
    root = tmp_path / "cn"
    (root / "instruments").mkdir(parents=True)
    (root / "instruments" / "csi300.txt").write_text("SH600000\t2010-01-01\t2026-12-21\n")
    for sym in ("sh600000", "sh000300"):
        (root / "features" / sym).mkdir(parents=True)
        (root / "features" / sym / "close.day.bin").write_bytes(b"")
    p = {"market": "csi300", "benchmark": "SH000300", "factors": ["rev_1m", "lowvol_60"]}
    assert not ls_engine.has_sectors(root)
    errors, warns = ls_engine.check_params(p, root, "2010-01-01", "2020-12-31")
    assert errors == [] and any("no sectors" in w for w in warns)
    assert ls_engine.job_for(p, root, "2010-01-01", "2020-12-31", "backtest")["filters"]["has_sector"] is False
    for bad in ({"neutralize": "sector"}, {"builder": "optimizer"}, {"sector_neutral": True}):
        assert "no $sector" in " ".join(ls_engine.check_params({**p, **bad}, root, "2010-01-01", "2020-12-31")[0])
    assert ls_engine.has_sectors(_qlib_root(tmp_path))  # the panel's folder says so in sophie_build.json


def test_sample_risk_is_the_old_variance():
    from sophie_factor_research.ls.worker import riskmodel

    rng = np.random.default_rng(2)
    names = [f"S{i}" for i in range(30)]
    r = pd.DataFrame(rng.normal(0, 0.01, (252, 30)), columns=names)
    w = pd.Series(rng.normal(0, 0.02, 30), index=names)
    rk = riskmodel.sample(names, r, None, {"shrink": 0.5})
    rc = (r - r.mean()).to_numpy()
    old = 252 * (0.5 * np.sum((rc @ w.to_numpy()) ** 2) / len(r) + 0.5 * np.sum(r.var().to_numpy() * w.to_numpy() ** 2))
    assert abs(rk.var(w) - old) < 1e-12


def _factor_panel(n=80, days=400, seed=3):
    """Returns driven by a market, 4 sectors and one style factor, plus noise: what toraniko should recover."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2020-01-01", periods=days)
    names = [f"S{i:02d}" for i in range(n)]
    sector = pd.DataFrame(np.tile([float(i % 4) for i in range(n)], (days, 1)), index=idx, columns=names)
    expo = pd.DataFrame(np.tile(rng.normal(size=n), (days, 1)), index=idx, columns=names)
    mkt, sec_f, sty_f = rng.normal(0, 0.01, days), rng.normal(0, 0.005, (days, 4)), rng.normal(0, 0.004, days)
    rets = (mkt[:, None] + sec_f[:, [i % 4 for i in range(n)]] + sty_f[:, None] * expo.to_numpy()
            + rng.normal(0, 0.01, (days, n)))
    rets = pd.DataFrame(rets, index=idx, columns=names)
    member = pd.DataFrame(True, index=idx, columns=names)
    return rets, sector, expo, member


def test_toraniko_risk_model_recovers_the_factors_and_drives_the_optimizer():
    pytest.importorskip("toraniko")
    pytest.importorskip("cvxpy")
    from sophie_factor_research.ls.worker import optimizer, riskmodel

    rets, sector, expo, member = _factor_panel()
    est = riskmodel.estimate(rets, None, sector, {"mom_12_1": expo}, member)
    assert {"market", "mom_12_1"} <= set(est["factor_returns"].columns) and len(est["factor_returns"]) == len(rets)
    t = rets.index[-1]
    names = list(rets.columns)
    o = {**optimizer.DEFAULTS, "risk_model": "toraniko"}
    rk = riskmodel.toraniko(names, rets.iloc[-252:], t, o, {"toraniko": est})
    # an equal-weight long book carries the market: its forecast is close to its realized variance
    w = pd.Series(1 / len(names), index=names)
    realized = float(252 * (rets.iloc[-252:] @ w).var())
    assert 0.7 < rk.var(w) / realized < 1.3
    # a style-tilted dollar-neutral book is mostly specific + style risk, far below the long book's
    tilt = pd.Series(np.sign(expo.iloc[-1]), index=names)
    tilt = tilt - tilt.mean()
    tilt = tilt / tilt.abs().sum() * 2
    assert rk.var(tilt) < rk.var(w * 2)
    alpha = pd.Series(np.linspace(-1, 1, len(names)), index=names)
    wt, rep = optimizer.optimize(alpha, rets.iloc[-252:], None, sector.iloc[-1], None, o, rk)
    assert rep["status"].startswith("optimal") and rep["risk_model"] == "toraniko" and abs(wt.sum()) < 1e-4
    assert rep["forecast_vol"] > 0


def test_bias_statistic_is_one_for_a_calibrated_forecast():
    from sophie_factor_research.ls.worker import riskmodel

    rng = np.random.default_rng(4)
    dates = pd.bdate_range("2015-01-30", periods=120, freq="BME")
    vol = 0.10  # annual
    held = {t: pd.Series([1.0], index=["A"]) for t in dates}
    fwd = pd.DataFrame({"A": rng.normal(0, vol * np.sqrt(21 / 252), len(dates))}, index=dates)
    days = {t: 21 for t in dates}
    good = riskmodel.bias(held, fwd, {t: vol ** 2 for t in dates}, days)
    low = riskmodel.bias(held, fwd, {t: (vol / 2) ** 2 for t in dates}, days)
    assert 0.8 < good["bias"] < 1.2 and low["bias"] > 1.6 and good["rebalances"] == 120
    assert riskmodel.bias(dict(list(held.items())[:5]), fwd, {t: vol ** 2 for t in dates}, days) is None


def test_check_params_risk_model(tmp_path):
    root = _qlib_root(tmp_path, fields=("close", "factor", "volume"))  # price fields only: no style needs shares
    errors, _ = ls_engine.check_params({"builder": "optimizer", "optimizer": {"risk_model": "barra"}, "filters": {"has_sector": False}},
                                       root, "2020-01-01", "2021-01-01")
    assert any("risk_model must be" in e for e in errors)
    _, warns = ls_engine.check_params({"optimizer": {"risk_model": "toraniko"}, "filters": {"has_sector": False}},
                                      root, "2020-01-01", "2021-01-01")
    assert any("only by builder optimizer" in w for w in warns)


def _kf_csv(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("This file was created by CRSP.\n\n" + header + "\n" + "\n".join(rows) + "\n\nCopyright 2026\n",
                    encoding="latin-1")


def test_external_factors_build(tmp_path):
    from sophie_factor_research import external

    days = pd.bdate_range("2020-01-01", periods=5)
    _kf_csv(tmp_path / next(k for k in external.KF if "5_Factors" in k), ",Mkt-RF,SMB,HML,RMW,CMA,RF",
            [f"{d:%Y%m%d},   1.00,  -0.50,  0.25,  0.10,  0.00,  0.01" for d in days])
    _kf_csv(tmp_path / next(k for k in external.KF if "Momentum" in k), ",Mom", [f"{d:%Y%m%d},  2.00" for d in days[1:]])
    m = external.build(tmp_path, log=lambda *_: None)
    df = pd.read_parquet(m["file"]).set_index("date")
    assert list(df.columns) == ["mkt_rf", "smb", "hml", "rmw", "cma", "rf", "mom"] and len(df) == 5
    assert df["mkt_rf"].iloc[0] == pytest.approx(0.01) and np.isnan(df["mom"].iloc[0]) and df["mom"].iloc[1] == pytest.approx(0.02)
    assert m["columns"]["mom"][0] == str(days[1].date()) and len(m["skipped"]) == 3  # 2 AQR + JKP missing


def test_attribution_recovers_planted_betas():
    from sophie_factor_research.ls.worker import attribution

    rng = np.random.default_rng(5)
    idx = pd.bdate_range("2015-01-01", periods=1500)
    fac = pd.DataFrame(rng.normal(0.0003, 0.01, (1500, 3)), index=idx, columns=["mkt_rf", "smb", "hml"])
    ret = 0.0004 + 0.2 * fac["mkt_rf"] - 0.5 * fac["smb"] + rng.normal(0, 0.003, 1500)
    a = attribution.attribute(pd.Series(ret, index=idx), fac, ["mkt_rf", "smb", "hml"])
    assert a["betas"]["mkt_rf"]["beta"] == pytest.approx(0.2, abs=0.03) and a["betas"]["smb"]["beta"] == pytest.approx(-0.5, abs=0.03)
    assert abs(a["betas"]["hml"]["t"]) < 3 and a["alpha_t"] > 3 and a["alpha_ann"] == pytest.approx(0.1, abs=0.03)
    assert "alpha" in attribution.summary_line("ff3", a)
    assert attribution.attribute(pd.Series(ret, index=idx).iloc[:50], fac, ["mkt_rf"]) is None


def test_factor_set_risk_model():
    pytest.importorskip("cvxpy")
    from sophie_factor_research.ls.worker import optimizer, riskmodel

    rng = np.random.default_rng(6)
    idx = pd.bdate_range("2019-01-01", periods=300)
    fac = pd.DataFrame(rng.normal(0, 0.01, (300, 6)), index=idx, columns=["mkt_rf", "smb", "hml", "rmw", "cma", "mom"])
    names = [f"S{i:02d}" for i in range(50)]
    betas = rng.normal(1, 0.3, 50)
    rets = pd.DataFrame(np.outer(fac["mkt_rf"], betas) + rng.normal(0, 0.01, (300, 50)), index=idx, columns=names)
    o = {**optimizer.DEFAULTS, "risk_model": "ff5_mom"}
    rk = riskmodel.RISK_MODELS["ff5_mom"](names, rets.iloc[-252:], idx[-1], o, {"factor_returns": fac})
    w = pd.Series(1 / 50, index=names)
    assert rk.model == "ff5_mom" and 0.7 < rk.var(w) / float(252 * (rets.iloc[-252:] @ w).var()) < 1.3
    stale = riskmodel.RISK_MODELS["capm"](names, rets.iloc[-252:], idx[-1], o, {"factor_returns": fac.iloc[:10]})
    assert stale.model.startswith("sample (no capm")
    wt, rep = optimizer.optimize(pd.Series(np.linspace(-1, 1, 50), index=names), rets.iloc[-252:], None, None, None, o, rk)
    assert rep["status"].startswith("optimal") and rep["risk_model"] == "ff5_mom"


def test_check_params_attribution(tmp_path):
    root = _qlib_root(tmp_path, fields=("close", "factor", "volume"))
    base = {"filters": {"has_sector": False}}
    errors, _ = ls_engine.check_params({**base, "attribution": ["ff9"]}, root, "2020-01-01", "2021-01-01")
    assert any("attribution must be" in e for e in errors)
    errors, _ = ls_engine.check_params({**base, "builder": "optimizer", "optimizer": {"risk_model": "ff5_mom"}}, root,
                                       "2020-01-01", "2021-01-01", factor_data=False)
    assert any("needs the us_factors dataset" in e for e in errors)
    errors, _ = ls_engine.check_params({**base, "attribution": False}, root, "2020-01-01", "2021-01-01", factor_data=False)
    assert not any("attribution" in e for e in errors)
