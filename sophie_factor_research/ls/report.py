"""Factor reports: single-factor research before any backtest (rank IC, its decay over horizons, quintile
spreads, stability, correlation between factors). Run by the same worker in "report" mode; saved under
SOPHIE_HOME/quant/factor_reports/<id>/ (job.json, report.json, worker.log), id = a hash of the job, so the same
question is answered from disk.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

NEXT = ("Next: keep factors with |rank IC| above about 0.02 and a t-stat above 2, prefer ones that are not highly "
        "correlated, then backtest them together: backtest({\"engine\": \"qlib_ls\", \"data\": ..., \"params\": "
        "{\"factors\": [...]}}) with an oos_start, and read rank IC, Q1..Q5 and the legs before the return.")


def report_dir(home, job: dict) -> Path:
    key = json.dumps({k: v for k, v in job.items() if k != "workdir"}, sort_keys=True, default=str)
    return Path(home.root) / "factor_reports" / hashlib.sha256(key.encode()).hexdigest()[:12]


def run_report(home, ds, params: dict, start: str, end: str, force: bool = False) -> tuple[Path, dict]:
    from sophie_factor_research.ls.engine import QlibLsEngine, check_params, job_for

    eng = QlibLsEngine(home)
    errors, warns = check_params(params, Path(ds.path), start, end, eng.available(), report=True)
    if errors:
        raise ValueError("; ".join(errors))
    job = job_for(params, Path(ds.path), start, end, mode="report")
    job["data"], job["data_fingerprint"] = ds.name, ds.fingerprint()
    out = report_dir(home, job)
    done = out / "report.json"
    if force or not done.is_file():
        out.mkdir(parents=True, exist_ok=True)
        eng.run_worker(job, out, timeout=int(params.get("timeout", 1800)))
    rep = json.loads(done.read_text())
    if rep.get("eligible_avg") is not None and rep["eligible_avg"] < 30:
        warns.append(f"only {rep['eligible_avg']:.0f} stocks pass the filters on an average date: ICs and quintiles "
                     "on so few names are noise; check the filters (their units differ by market, see backtest_guide)")
    rep["warnings"] = warns
    rep["id"] = out.name
    return out, rep


def _f(v, pct=False):
    if v is None:
        return "-"
    return f"{v:.1%}" if pct else f"{v:.3f}"


def format_report(rep: dict) -> str:
    """A short table per factor and the most correlated pairs; the full report stays in report.json."""
    hs = rep.get("horizons", [])
    head = ["factor", "rank IC", "IC t", "hit", "Q5-Q1/period"] + [f"IC {h}d" for h in hs] + ["autocorr"]
    lines = [f"Factor report {rep['id']} on {rep['market']}, {rep['start']} to {rep['end']}, {rep['periods']} "
             f"{'monthly' if rep['rebalance'] == 'M' else 'weekly'} periods, trade lag {rep['lag']} day(s):", "",
             "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for n, r in rep["factors"].items():
        cells = [n, _f(r["ic_mean"]), _f(r["ic_t"]), _f(r["ic_hit"], True), _f(r["q5_minus_q1"], True)]
        cells += [_f(r["ic_by_horizon"].get(str(h))) for h in hs] + [_f(r["rank_autocorr"])]
        lines.append("| " + " | ".join(cells) + " |")
    corr = rep.get("correlation", {})
    pairs = sorted({(a, b, v) for a, row in corr.items() for b, v in row.items() if a < b and v is not None},
                   key=lambda x: -abs(x[2]))[:3]
    if pairs:
        lines += ["", "Most correlated pairs: " + "; ".join(f"{a} / {b} {v:.2f}" for a, b, v in pairs)]
    lines += ["", "Rank IC: Spearman of the signed factor with the next period's return (trade to trade). IC t: mean / "
              "std x sqrt(periods). Hit: share of periods with IC > 0. Q5-Q1: top minus bottom quintile, mean return "
              "per period. Autocorr: rank stability month to month (high = cheap to trade)."]
    lines += [f"Warning: {w}" for w in rep.get("warnings", [])]
    lines.append(NEXT)
    return "\n".join(lines)
