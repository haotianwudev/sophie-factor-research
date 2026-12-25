"""The qlib_ls worker: runs ONE job inside qlib's own environment, as a plain script:

    <qlib python> -I main.py <job.json>

It imports qlib, pandas, numpy and its sibling modules (factors, filters, lsmath; models, optimizer and riskmodel
when the job asks for them; toraniko and polars for the toraniko risk model), nothing from SOPHIE or this package (neither is installed in qlib's environment). `-I` drops the
script's folder from sys.path, so it is put back explicitly.

job.json (written by sophie_factor_research.ls.engine):
    mode ("backtest" | "report"), provider_uri, market, benchmark, start, end, oos_start, factors [names],
    filters {name: threshold | false}, neutralize ("none" | "sector"), model ("composite" | "ic_weighted" | "lgbm"),
    train_years, ic_lookback, builder ("quantile" | "optimizer"), sector_neutral, optimizer {...},
    factor_returns (the us_factors Parquet, or null), attribution [factor set names],
    rebalance (M | W), lag, quantile, cost_bps, borrow_bps, horizons [days, report mode], workdir

backtest writes: report.csv (daily equity and legs), periods.csv (per rebalance), ic.csv, quantiles.csv,
result.json {metrics, notes, warnings}. report writes: report.json (per-factor tables). Both print
SOPHIE_WORKER_DONE last.
"""

from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import filters as flt  # noqa: E402
import lsmath  # noqa: E402
from factors import EXPOSURE_FACTORS, FACTORS  # noqa: E402

PER_YEAR = {"M": 12, "W": 52}


def _wide(df: pd.DataFrame, col: str) -> pd.DataFrame:
    w = df[col].unstack(level="instrument")
    w.index = pd.DatetimeIndex(w.index)
    return w.sort_index()


def _needs_sector(job: dict) -> bool:
    return (job.get("neutralize") == "sector" or bool(job.get("sector_neutral")) or job.get("builder") == "optimizer"
            or "has_sector" in flt.resolve(job.get("filters")))


def load(job: dict) -> dict:
    """Everything the layers need, from qlib: daily close, the factors and filter values, sectors, membership,
    the benchmark's daily returns."""
    import qlib
    from qlib.constant import REG_US
    from qlib.data import D

    qlib.init(provider_uri=job["provider_uri"], region=REG_US, kernels=int(job.get("kernels") or 1))
    names = list(dict.fromkeys(list(job["factors"]) + list(job.get("exposure_factors") or [])))
    active = flt.resolve(job.get("filters"))
    fields, labels = ["$close"], ["close"]
    fields += [FACTORS[n]["expr"] for n in names]
    labels += [f"f:{n}" for n in names]
    fields += [flt.FILTERS[n]["expr"] for n in active if flt.FILTERS[n]["op"] != "notna"]
    labels += [f"x:{n}" for n in active if flt.FILTERS[n]["op"] != "notna"]
    if _needs_sector(job):
        fields.append("$sector")
        labels.append("sector")
    # only the market's members in the period and the benchmark, with their whole history in it (a China folder
    # holds 6,000+ stocks; loading them all for a 300-stock index ran the machine out of memory)
    spans = D.list_instruments(D.instruments(job["market"]), start_time=job["start"], end_time=job["end"])
    bench_sym = job["benchmark"]
    symbols = sorted(set(spans) | {bench_sym})
    raw = D.features(symbols, fields, start_time=job["start"], end_time=job["end"])
    raw.columns = labels
    close = _wide(raw, "close")
    bench = close[bench_sym].pct_change(fill_method=None) if bench_sym in close.columns else None
    member = pd.DataFrame(False, index=close.index, columns=close.columns)
    for sym, periods in spans.items():
        if sym not in member.columns:
            continue
        for a, b in periods:
            member.loc[(member.index >= pd.Timestamp(a)) & (member.index <= pd.Timestamp(b)), sym] = True
    if bench_sym in member.columns:
        member[bench_sym] = False
    return {"close": close, "bench": bench, "member": member,
            "factors": {n: _wide(raw, f"f:{n}") for n in names},
            "filters": {n: _wide(raw, f"x:{n}") for n in active if flt.FILTERS[n]["op"] != "notna"},
            "sector": _wide(raw, "sector") if "sector" in raw.columns else None}


def load_factor_returns(job: dict) -> pd.DataFrame | None:
    """The us_factors dataset (daily decimal factor returns, index = date) when the job has it, else None."""
    path = job.get("factor_returns")
    if not path:
        return None
    df = pd.read_parquet(path)
    df["date"] = pd.to_datetime(df["date"])
    return df.set_index("date").sort_index()


def toraniko_estimate(job: dict, data: dict, rets: pd.DataFrame) -> dict:
    """The toraniko factor model's daily factor returns and residuals over the whole run, from the folder's style
    factors (exposure_factors), sectors and market value (from `size` = log market value; equal weights without it)."""
    import riskmodel

    styles = {n: data["factors"][n] for n in job.get("exposure_factors") or [] if n in data["factors"]}
    if not styles:
        raise SystemExit("toraniko risk model: the folder has none of the style factors " + ", ".join(EXPOSURE_FACTORS))
    mcap = np.exp(data["factors"]["size"]) if "size" in data["factors"] else None
    return riskmodel.estimate(rets, mcap, data["sector"], styles, data["member"])


def universe(job: dict, data: dict, dates) -> tuple[pd.DataFrame, dict]:
    """Layer 3: members on each signal date that pass every active filter, and the mean number each filter
    excluded per date (counted among members, each filter on its own)."""
    member = data["member"].loc[dates]
    eligible = member.copy()
    excluded = {}
    for name, threshold in flt.resolve(job.get("filters")).items():
        f = flt.FILTERS[name]
        if f["op"] == "notna":
            ok = data["sector"].loc[dates].reindex(columns=member.columns).notna() if data["sector"] is not None else member & False
        else:
            v = data["filters"][name].loc[dates].reindex(columns=member.columns)
            ok = v >= float(threshold)
        excluded[name] = float((member & ~ok).sum(axis=1).mean())
        eligible &= ok
    return eligible, excluded


def signals(job: dict, data: dict, windows: list[tuple]) -> dict:
    """Layers 2-3 on the signal dates: the eligible universe, each factor's ranks (sector-demeaned if asked), the
    forward window returns and the model's score."""
    dates = pd.DatetimeIndex([t for t, _, _ in windows])
    eligible, excluded = universe(job, data, dates)
    ranked = {n: lsmath.clip_rank(data["factors"][n].loc[dates].where(eligible)) for n in job["factors"]}
    style = {n: lsmath.clip_rank(data["factors"][n].loc[dates].where(eligible)) for n in job.get("exposure_factors") or []}
    if job.get("neutralize") == "sector" and data["sector"] is not None:
        sector = data["sector"].loc[dates]
        ranked = {n: lsmath.sector_demean(r, sector) for n, r in ranked.items()}
    signs = {n: int(FACTORS[n]["sign"]) for n in ranked}
    fwd = lsmath.window_returns(data["close"], windows)
    model, extra = job.get("model", "composite"), {}
    if model == "ic_weighted":
        score, wts = lsmath.ic_weighted(ranked, signs, fwd, windows, lookback=int(job.get("ic_lookback", 36)))
        extra["factor_weights_mean"] = {f: float(wts[f].mean()) for f in wts.columns}
        extra["factor_weights_last"] = {f: float(wts[f].iloc[-1]) for f in wts.columns}
    elif model == "lgbm":
        import models

        feats = {n: r * signs[n] for n, r in ranked.items()}
        score, importance, fits = models.lgbm_walk_forward(feats, fwd, windows, int(job.get("train_years", 5)),
                                                           int(job.get("seed", 0)))
        extra["feature_importance"] = importance
        extra["retrains"] = fits
    else:
        score = lsmath.composite(ranked, signs)
    return {"dates": dates, "eligible": eligible, "excluded": excluded, "ranked": ranked, "signs": signs,
            "fwd": fwd, "score": score.where(eligible), "model_extra": extra, "style": style}


def run_backtest(job: dict, out: Path) -> None:
    data = load(job)
    close, bench = data["close"], data["bench"]
    freq, lag = job.get("rebalance", "M"), int(job.get("lag", 1))
    windows = lsmath.trade_windows(close.index, lsmath.rebalance_dates(close.index, freq), lag)
    sig = signals(job, data, windows)
    score, q = sig["score"], float(job.get("quantile", 0.2))
    sector_t = data["sector"].loc[sig["dates"]] if data["sector"] is not None else None
    rets = close.pct_change(fill_method=None)
    opt_reports, fallbacks = [], 0
    fac = load_factor_returns(job)
    risk_ctx, forecasts = {}, {}  # risk models' shared estimates; {model: {t: forecast annual variance of the book}}

    if job.get("builder") == "optimizer":
        import optimizer

        import riskmodel

        opts = dict(job.get("optimizer") or {})
        o = {**optimizer.DEFAULTS, **opts}
        look = int(o["lookback"])
        # the model the optimizer uses; with toraniko the in-house sample model is graded on the same books (the check)
        graded = ["sample"] if o["risk_model"] == "sample" else [o["risk_model"], "sample"]
        if o["risk_model"] == "toraniko":
            risk_ctx["toraniko"] = toraniko_estimate(job, data, rets)
        if o["risk_model"] in riskmodel.EXTERNAL:
            if fac is None:
                raise SystemExit(f"risk_model {o['risk_model']} needs the us_factors dataset (factor_data_sync)")
            risk_ctx["factor_returns"] = fac

        def build(t, d0, prev):
            nonlocal fallbacks
            alpha = score.loc[t].dropna() if t in score.index else pd.Series(dtype=float)
            if len(alpha) < 20:
                return None
            hist = rets.loc[:t].iloc[-look:]
            names = list(alpha.index)
            models = {m: riskmodel.RISK_MODELS[m](names, hist, t, o, risk_ctx) for m in graded}
            w, rep = optimizer.optimize(alpha, hist, bench.loc[hist.index] if bench is not None else None,
                                        sector_t.loc[t] if sector_t is not None else None, prev, opts, models[graded[0]])
            rep["date"] = str(t.date())
            opt_reports.append(rep)
            if w is None:
                fallbacks += 1
                w = lsmath.quantile_weights(alpha, q, sector_t.loc[t] if job.get("sector_neutral") and sector_t is not None else None)
            for m, rk in models.items():
                forecasts.setdefault(m, {})[t] = rk.var(w)
            return w
    else:
        def build(t, d0, prev):
            if t not in score.index:
                return None
            return lsmath.quantile_weights(score.loc[t], q, sector_t.loc[t] if job.get("sector_neutral") and sector_t is not None else None)

    held = {}  # the target weights of every rebalance, for the exposure report

    def build_and_keep(t, d0, prev):
        w = build(t, d0, prev)
        if w is not None and len(w):
            held[t] = w
        return w

    daily, periods = lsmath.simulate(close, windows, build_and_keep, cost_bps=float(job.get("cost_bps", 5)),
                                     borrow_bps=float(job.get("borrow_bps", 50)), capital=float(job.get("account", 1_000_000)))
    if daily.empty:
        raise SystemExit("no portfolio could be formed: too few eligible stocks with scores")
    daily["bench"] = bench.reindex(daily.index) if bench is not None else np.nan
    daily.to_csv(out / "report.csv")
    periods.to_csv(out / "periods.csv")
    ic = lsmath.rank_ic(score, sig["fwd"])
    ic.rename("rank_ic").to_csv(out / "ic.csv")
    qt = lsmath.quantile_returns(score, sig["fwd"])
    qt.to_csv(out / "quantiles.csv")
    per_year = PER_YEAR.get(freq, 12)
    factor_ic = {n: lsmath.ic_summary(lsmath.rank_ic((sig["ranked"][n] * sig["signs"][n]).where(sig["eligible"]), sig["fwd"]),
                                      per_year)["ic_mean"] for n in sig["ranked"]}
    m = {**lsmath.ic_summary(ic, per_year)}
    m.update({
        "long_leg_ann": lsmath.annualized(daily["long_ret"]), "short_leg_ann": lsmath.annualized(daily["short_ret"]),
        "bench_ann": lsmath.annualized(daily["bench"]) if bench is not None else None,
        "beta": lsmath.beta(daily["ls_ret"], daily["bench"]) if bench is not None else None,
        "avg_turnover": float(periods["turnover"].iloc[1:].mean()) if len(periods) > 1 else None,
        "avg_names_per_side": float(periods[["n_long", "n_short"]].mean().mean()),
        "avg_gross": float(periods["gross"].mean()),
        "cost_drag_ann": float(daily["cost"].sum() / daily["equity"].mean() / (len(daily) / 252)),
        "borrow_drag_ann": float(daily["borrow"].sum() / daily["equity"].mean() / (len(daily) / 252)),
        "quintile_mean_returns": {c: float(qt[c].mean()) for c in qt.columns} if len(qt) else {},
        "q5_minus_q1": float((qt.iloc[:, -1] - qt.iloc[:, 0]).mean()) if len(qt) else None,
        "factor_rank_ic": factor_ic, "rebalances": int(len(periods)),
        "eligible_avg": float(sig["eligible"].sum(axis=1).mean()), "filter_excluded_avg": sig["excluded"],
        "model": job.get("model", "composite"), "builder": job.get("builder", "quantile"),
        "neutralize": job.get("neutralize", "none"), "sector_neutral": bool(job.get("sector_neutral")),
        **sig["model_extra"],
    })
    if opt_reports:
        ok = [r for r in opt_reports if r.get("status", "").startswith("optimal")]
        m["optimizer"] = {"solves": len(opt_reports), "fallbacks": fallbacks,
                          "avg_names": float(np.mean([r["names"] for r in ok])) if ok else None,
                          "binding_share": {b: float(np.mean([b in r.get("binding", []) for r in ok])) if ok else None
                                            for b in ("gross", "max_weight", "max_beta", "max_sector")}}
    if forecasts:
        import riskmodel

        pos = {d: i for i, d in enumerate(close.index)}
        days = {t: pos[d1] - pos[d0] for t, d0, d1 in windows}
        m["risk_check"] = {k: riskmodel.bias(held, sig["fwd"], f, days) for k, f in forecasts.items()}
        m["risk_model"] = next(iter(forecasts))
    if fac is not None and job.get("attribution"):
        import attribution as attr
        from factors import FACTOR_SETS

        oos = pd.Timestamp(job["oos_start"]) if job.get("oos_start") else None
        m["attribution"] = {}
        for name in job["attribution"]:
            cols = FACTOR_SETS[name]["columns"]
            m["attribution"][name] = {
                "all": attr.attribute(daily["ls_ret"], fac, cols),
                "oos": attr.attribute(daily["ls_ret"][daily.index >= oos], fac, cols) if oos is not None else None}
    m["gate"] = lsmath.gate(m, daily["ls_ret"], daily["bench"] if bench is not None else None, job.get("oos_start"))
    ex = lsmath.exposures(held, sig["style"]) if sig["style"] else pd.DataFrame()
    if len(ex):
        ex.to_csv(out / "exposures.csv")
        m["exposures"] = {f: float(ex[f].mean()) for f in ex.columns}
        m["exposures_oos"] = ({f: float(ex.loc[ex.index >= pd.Timestamp(job["oos_start"]), f].mean()) for f in ex.columns}
                              if job.get("oos_start") else None)
    warns, notes = [], [
        f"dollar-neutral long/short: {job.get('builder', 'quantile')} portfolio on a {job.get('model', 'composite')} score of "
        f"{', '.join(job['factors'])}" + (" (ranks demeaned within sector)" if job.get("neutralize") == "sector" else "")
        + (" , sector-neutral quantiles" if job.get("sector_neutral") else "")
        + f"; rebalance {freq}, trade {lag} day(s) after the signal at the close",
        f"universe: index members passing {', '.join(flt.resolve(job.get('filters'))) or 'no filters'} "
        f"(about {m['eligible_avg']:.0f} stocks per rebalance)",
        f"costs {job.get('cost_bps', 5)} bp per side traded, borrow {job.get('borrow_bps', 50)} bp a year on shorts",
        "rank IC and quintiles use the same trade-to-trade window the portfolio earns",
        "long_leg_ann / short_leg_ann are each basket's own return: the book earns long minus short, so a short "
        "leg that rises loses money; the spread comes from the long leg beating the short leg",
    ]
    if job.get("model") == "lgbm":
        notes.append(f"LightGBM retrained each year on the {job.get('train_years', 5)} years before it (labels that "
                     f"overlap the test year purged): no score before {sig['model_extra']['retrains'][0]['test_year'] if sig['model_extra'].get('retrains') else '?'}")
    if m["beta"] is not None and abs(m["beta"]) > 0.2:
        warns.append(f"beta to {job['benchmark']} is {m['beta']:.2f}: dollar-neutral is not market-neutral here")
    if m["ic_mean"] is not None and abs(m["ic_mean"]) < 0.02:
        warns.append(f"mean rank IC {m['ic_mean']:.3f}: the ranking is close to noise")
    if m.get("exposures"):
        top = max(m["exposures"], key=lambda f: abs(m["exposures"][f]) if m["exposures"][f] == m["exposures"][f] else -1)
        v = m["exposures"][top]
        notes.append("what the book bets on (long minus short mean rank, -1..1; + = higher values of the factor): "
                     + ", ".join(f"{f} {x:+.2f}" for f, x in sorted(m["exposures"].items(), key=lambda kv: -abs(kv[1]))))
        if abs(v) >= 0.25 and top not in job["factors"]:
            warns.append(f"the book's largest exposure is {top} ({v:+.2f}), which is not one of its factors: the result "
                         f"may be a {top} bet more than the strategy's own signal")
    for name, parts in (m.get("attribution") or {}).items():
        import attribution as attr

        for part, a in parts.items():
            if a:
                notes.append(("out of sample " if part == "oos" else "") + attr.summary_line(name, a))
    att = m.get("attribution") or {}
    raw, multi = (att.get("capm") or {}).get("all"), next((att[n]["all"] for n in att if n != "capm" and att[n].get("all")), None)
    if raw and multi and raw["alpha_t"] >= 2 and multi["alpha_t"] < 2:
        big = max(multi["betas"].items(), key=lambda kv: abs(kv[1]["contrib_ann"]))
        warns.append(f"known factors explain the return: alpha t {raw['alpha_t']:.1f} against the market alone, "
                     f"{multi['alpha_t']:.1f} against {next(n for n in att if n != 'capm' and att[n].get('all'))} "
                     f"(largest contribution: {big[0]} {big[1]['contrib_ann']:+.1%} a year)")
    for k, b in (m.get("risk_check") or {}).items():
        if b:
            notes.append(f"risk model {k}: bias statistic {b['bias']:.2f} over {b['rebalances']} rebalances "
                         f"(1 = calibrated; 95% band {b['band_95'][0]}-{b['band_95'][1]}; above: risk under-forecast), "
                         f"mean forecast volatility {b['forecast_vol_ann']:.1%}")
            if not b["band_95"][0] <= b["bias"] <= b["band_95"][1]:
                warns.append(f"risk model {k} is not calibrated on this book: bias {b['bias']:.2f} "
                             + ("(it under-forecasts risk)" if b["bias"] > 1 else "(it over-forecasts risk)"))
    if fallbacks:
        warns.append(f"the optimizer failed on {fallbacks} of {len(opt_reports)} rebalances (quantile weights used instead)")
    if m["quintile_mean_returns"]:
        qs = list(m["quintile_mean_returns"].values())
        if not all(a <= b for a, b in zip(qs, qs[1:])):
            notes.append("quintile returns are not monotonic from Q1 to Q5")
    (out / "result.json").write_text(json.dumps({"metrics": m, "notes": notes, "warnings": warns}, indent=2, default=float))


def run_report(job: dict, out: Path) -> None:
    data = load(job)
    close = data["close"]
    freq, lag = job.get("rebalance", "M"), int(job.get("lag", 1))
    per_year = PER_YEAR.get(freq, 12)
    rebal = lsmath.rebalance_dates(close.index, freq)
    windows = lsmath.trade_windows(close.index, rebal, lag)
    sig = signals({**job, "model": "composite"}, data, windows)
    signed = {n: (sig["ranked"][n] * sig["signs"][n]) for n in sig["ranked"]}
    signed["composite"] = sig["score"]
    horizons = [int(h) for h in job.get("horizons") or [1, 5, 21, 63]]
    fwd_h = {h: lsmath.horizon_returns(close, sig["dates"], h, lag) for h in horizons}
    rows = {}
    for n, s in signed.items():
        ic_w = lsmath.rank_ic(s, sig["fwd"])
        summ = lsmath.ic_summary(ic_w, per_year)
        qt = lsmath.quantile_returns(s, sig["fwd"])
        by_year = ic_w.groupby(ic_w.index.year).mean() if len(ic_w) else pd.Series(dtype=float)
        rows[n] = {
            "about": FACTORS[n]["about"] if n in FACTORS else "equal-weight average of the signed factor ranks",
            "expr": FACTORS[n]["expr"] if n in FACTORS else None, "sign": sig["signs"].get(n),
            **summ,
            "ic_by_horizon": {str(h): lsmath.ic_summary(lsmath.rank_ic(s, fwd_h[h]), per_year)["ic_mean"] for h in horizons},
            "quintiles": {c: float(qt[c].mean()) for c in qt.columns} if len(qt) else {},
            "q5_minus_q1": float((qt.iloc[:, -1] - qt.iloc[:, 0]).mean()) if len(qt) else None,
            "rank_autocorr": lsmath.rank_autocorr(s, list(sig["dates"])),
            "ic_by_year": {str(k): float(v) for k, v in by_year.items()},
            "coverage": float(s.notna().sum(axis=1).mean()),
        }
    corr = lsmath.factor_correlation(signed, list(sig["dates"]))
    report = {"factors": rows, "correlation": {a: {b: (None if pd.isna(v) else float(v)) for b, v in r.items()}
                                               for a, r in corr.to_dict().items()},
              "rebalance": freq, "lag": lag, "horizons": horizons, "start": job["start"], "end": job["end"],
              "periods": int(len(windows)), "market": job["market"], "eligible_avg": float(sig["eligible"].sum(axis=1).mean()),
              "filters": flt.resolve(job.get("filters")), "neutralize": job.get("neutralize", "none")}
    (out / "report.json").write_text(json.dumps(report, indent=2, default=float))


def main(job_path: str) -> int:
    warnings.filterwarnings("ignore")
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    out = Path(job["workdir"])
    (run_report if job.get("mode") == "report" else run_backtest)(job, out)
    print("SOPHIE_WORKER_DONE", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
