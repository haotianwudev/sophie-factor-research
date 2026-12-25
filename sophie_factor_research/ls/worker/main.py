"""The qlib_ls worker: runs ONE job inside qlib's own environment, as a plain script:

    <qlib python> -I main.py <job.json>

It imports qlib, pandas, numpy and its two sibling modules (factors, lsmath), nothing from SOPHIE or this
package (neither is installed in qlib's environment). `-I` drops the script's folder from sys.path, so it is put
back explicitly.

job.json (written by sophie_factor_research.ls.engine):
    mode ("backtest" | "report"), provider_uri, market, benchmark, start, end, factors [names],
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

import lsmath  # noqa: E402
from factors import FACTORS  # noqa: E402

PER_YEAR = {"M": 12, "W": 52}


def _wide(df: pd.DataFrame, col: str) -> pd.DataFrame:
    w = df[col].unstack(level="instrument")
    w.index = pd.DatetimeIndex(w.index)
    return w.sort_index()


def load(job: dict):
    """(close, ranked factors {name: wide}, signs, eligible mask, benchmark returns) from qlib."""
    import qlib
    from qlib.constant import REG_US
    from qlib.data import D

    qlib.init(provider_uri=job["provider_uri"], region=REG_US, kernels=int(job.get("kernels") or 1))
    names = list(job["factors"])
    fields = ["$close"] + [FACTORS[n]["expr"] for n in names]
    labels = ["close"] + names
    raw = D.features(D.instruments("all"), fields, start_time=job["start"], end_time=job["end"])
    raw.columns = labels
    close = _wide(raw, "close")
    bench_sym = job["benchmark"]
    bench = close[bench_sym].pct_change(fill_method=None) if bench_sym in close.columns else None
    spans = D.list_instruments(D.instruments(job["market"]), start_time=job["start"], end_time=job["end"])
    eligible = pd.DataFrame(False, index=close.index, columns=close.columns)
    for sym, periods in spans.items():
        if sym not in eligible.columns:
            continue
        for a, b in periods:
            eligible.loc[(eligible.index >= pd.Timestamp(a)) & (eligible.index <= pd.Timestamp(b)), sym] = True
    if bench_sym in eligible.columns:
        eligible[bench_sym] = False
    ranked = {n: lsmath.clip_rank(_wide(raw, n).where(eligible)) for n in names}
    signs = {n: int(FACTORS[n]["sign"]) for n in names}
    return close, ranked, signs, eligible, bench


def run_backtest(job: dict, out: Path) -> None:
    close, ranked, signs, eligible, bench = load(job)
    freq, lag = job.get("rebalance", "M"), int(job.get("lag", 1))
    score = lsmath.composite(ranked, signs)
    rebal = lsmath.rebalance_dates(close.index, freq)
    windows = lsmath.trade_windows(close.index, rebal, lag)
    daily, periods = lsmath.long_short(close, score, eligible, windows, quantile=float(job.get("quantile", 0.2)),
                                       cost_bps=float(job.get("cost_bps", 5)), borrow_bps=float(job.get("borrow_bps", 50)),
                                       capital=float(job.get("account", 1_000_000)))
    if daily.empty:
        raise SystemExit("no portfolio could be formed: too few eligible stocks with scores")
    daily["bench"] = bench.reindex(daily.index) if bench is not None else np.nan
    daily.to_csv(out / "report.csv")
    periods.to_csv(out / "periods.csv")
    fwd = lsmath.window_returns(close, windows)
    ic = lsmath.rank_ic(score.where(eligible), fwd)
    ic.rename("rank_ic").to_csv(out / "ic.csv")
    q = lsmath.quantile_returns(score.where(eligible), fwd)
    q.to_csv(out / "quantiles.csv")
    per_year = PER_YEAR.get(freq, 12)
    factor_ic = {n: lsmath.ic_summary(lsmath.rank_ic((ranked[n] * signs[n]).where(eligible), fwd), per_year)["ic_mean"]
                 for n in ranked}
    m = {**lsmath.ic_summary(ic, per_year)}
    m.update({
        "long_leg_ann": lsmath.annualized(daily["long_ret"]), "short_leg_ann": lsmath.annualized(daily["short_ret"]),
        "bench_ann": lsmath.annualized(daily["bench"]) if bench is not None else None,
        "beta": lsmath.beta(daily["ls_ret"], daily["bench"]) if bench is not None else None,
        "avg_turnover": float(periods["turnover"].iloc[1:].mean()) if len(periods) > 1 else None,
        "avg_names_per_side": float(periods["n_long"].mean()),
        "cost_drag_ann": float(daily["cost"].sum() / daily["equity"].mean() / (len(daily) / 252)),
        "borrow_drag_ann": float(daily["borrow"].sum() / daily["equity"].mean() / (len(daily) / 252)),
        "quintile_mean_returns": {c: float(q[c].mean()) for c in q.columns} if len(q) else {},
        "q5_minus_q1": float((q.iloc[:, -1] - q.iloc[:, 0]).mean()) if len(q) else None,
        "factor_rank_ic": factor_ic, "rebalances": int(len(periods)),
    })
    warns, notes = [], [
        f"dollar-neutral quantile long/short: top and bottom {float(job.get('quantile', 0.2)):.0%} by an equal-weight "
        f"composite of {', '.join(job['factors'])}; rebalance {freq}, trade {lag} day(s) after the signal at the close",
        f"costs {job.get('cost_bps', 5)} bp per side traded, borrow {job.get('borrow_bps', 50)} bp a year on shorts",
        "rank IC and quintiles use the same trade-to-trade window the portfolio earns",
        "long_leg_ann / short_leg_ann are each basket's own return: the book earns long minus short, so a short "
        "leg that rises loses money; the spread comes from the long leg beating the short leg",
    ]
    if m["beta"] is not None and abs(m["beta"]) > 0.2:
        warns.append(f"beta to {job['benchmark']} is {m['beta']:.2f}: dollar-neutral is not market-neutral here")
    if m["ic_mean"] is not None and abs(m["ic_mean"]) < 0.02:
        warns.append(f"mean rank IC {m['ic_mean']:.3f}: the composite's ranking is close to noise")
    if m["q5_minus_q1"] is not None and m["quintile_mean_returns"]:
        qs = list(m["quintile_mean_returns"].values())
        if not all(a <= b for a, b in zip(qs, qs[1:])):
            notes.append("quintile returns are not monotonic from Q1 to Q5")
    (out / "result.json").write_text(json.dumps({"metrics": m, "notes": notes, "warnings": warns}, indent=2, default=float))


def run_report(job: dict, out: Path) -> None:
    close, ranked, signs, eligible, _ = load(job)
    freq, lag = job.get("rebalance", "M"), int(job.get("lag", 1))
    per_year = PER_YEAR.get(freq, 12)
    rebal = lsmath.rebalance_dates(close.index, freq)
    signed = {n: (ranked[n] * signs[n]) for n in ranked}
    signed["composite"] = lsmath.composite(ranked, signs).where(eligible)
    horizons = [int(h) for h in job.get("horizons") or [1, 5, 21, 63]]
    fwd_h = {h: lsmath.horizon_returns(close, rebal, h, lag) for h in horizons}
    windows = lsmath.trade_windows(close.index, rebal, lag)
    fwd_w = lsmath.window_returns(close, windows)
    rows = {}
    for n, s in signed.items():
        ic_w = lsmath.rank_ic(s, fwd_w)
        summ = lsmath.ic_summary(ic_w, per_year)
        q = lsmath.quantile_returns(s, fwd_w)
        by_year = ic_w.groupby(ic_w.index.year).mean() if len(ic_w) else pd.Series(dtype=float)
        rows[n] = {
            "about": FACTORS[n]["about"] if n in FACTORS else "equal-weight average of the signed factor ranks",
            "expr": FACTORS[n]["expr"] if n in FACTORS else None, "sign": signs.get(n),
            **summ,
            "ic_by_horizon": {str(h): lsmath.ic_summary(lsmath.rank_ic(s, fwd_h[h]), per_year)["ic_mean"] for h in horizons},
            "quintiles": {c: float(q[c].mean()) for c in q.columns} if len(q) else {},
            "q5_minus_q1": float((q.iloc[:, -1] - q.iloc[:, 0]).mean()) if len(q) else None,
            "rank_autocorr": lsmath.rank_autocorr(s, list(rebal)),
            "ic_by_year": {str(k): float(v) for k, v in by_year.items()},
            "coverage": float(s.loc[s.index.isin(rebal)].notna().sum(axis=1).mean()),
        }
    corr = lsmath.factor_correlation(signed, list(rebal))
    report = {"factors": rows, "correlation": {a: {b: (None if pd.isna(v) else float(v)) for b, v in r.items()}
                                               for a, r in corr.to_dict().items()},
              "rebalance": freq, "lag": lag, "horizons": horizons, "start": job["start"], "end": job["end"],
              "periods": int(len(windows)), "market": job["market"]}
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
