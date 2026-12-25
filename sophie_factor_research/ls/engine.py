"""The `qlib_ls` engine: cross-sectional factor long/short on a qlib folder, registered in SOPHIE through the
`sophie_code.quant_engines` entry point. It runs out of process in qlib's environment (IsolatedEngine, as SOPHIE's
own `qlib` engine does); the worker (ls/worker/main.py) does the data loading and the math (ls/worker/lsmath.py).

Layers in this version (plan step 3): factors from the registry (ls/worker/factors.py), clipped and ranked per
day, combined by an equal-weight composite (layer 2); eligibility = point-in-time index membership (layer 3, the
first filter); a dollar-neutral quantile portfolio (layer 4); a vectorized backtest with costs and borrow
(layer 5). LightGBM walk-forward, more filters, sector neutralization and the optimizer come in step 5.
"""

from __future__ import annotations

import json
from pathlib import Path

from sophie_code.quant.engines import EngineResult
from sophie_code.quant.engines.isolated import IsolatedEngine

from sophie_factor_research.ls.worker.factors import DEFAULT_FACTORS, FACTORS

WORKER = Path(__file__).resolve().parent / "worker" / "main.py"
KNOWN = {"market", "benchmark", "factors", "rebalance", "lag", "quantile", "cost_bps", "borrow_bps", "account",
         "kernels", "timeout"}
VERSION = 1  # bump when a change moves results

GUIDE = """## qlib_ls engine (factor long/short, sophie-factor-research)

Cross-sectional long/short on a qlib folder (role `qlib`), e.g. `sp500_qlib` from the equity panel. What it does,
layer by layer:
1. **Factors:** each name in `factors` is a qlib expression from the registry (`factor_report` lists them all),
   clipped at the 1st/99th percentile and ranked across stocks each day, signed so higher = expected better.
2. **Model:** an equal-weight average of the signed ranks (the composite score). No fitting, so nothing is
   learned from the test period; choosing factors is still a choice: hold out `oos_start` for that.
3. **Filter:** only stocks in the point-in-time `market` on the signal date (the benchmark never).
4. **Portfolio:** long the top `quantile`, short the bottom, equal weight, 1x equity each side (dollar-neutral).
5. **Backtest:** signal at the close of the last trading day of each month (or week); trade `lag` day(s) later
   at the close; hold with drift; costs per side traded and borrow on the short leg.

params:
- `market` ("sp500"): instrument list; `benchmark` ("SPY"): for beta and context
- `factors` ({defaults}): names from the registry
- `rebalance` "M" | "W"; `lag` (1) trading days from signal to trade; `quantile` (0.2)
- `cost_bps` (5) per side traded; `borrow_bps` (50) a year on shorts; `account` (1,000,000)
- `timeout` seconds (1800)

Read first: rank IC (is the ranking real? above 0.02 is something, 0.05 strong), Q1..Q5 (monotonic?), the legs,
beta (near 0?), then return after costs. `long_leg_ann` and `short_leg_ann` are each basket's own return: the book
earns long minus short, so the short side "works" when its stocks fall (short_leg_ann below the benchmark's). The panel is survivors only: the short side
misses the stocks that later failed, so every short-leg number is flattered.

Example:
```json
{{"name": "mom+rev+lowvol monthly", "engine": "qlib_ls", "data": "sp500_qlib", "start": "2006-01-01",
 "end": "2026-12-23", "oos_start": "2020-01-01",
 "params": {{"factors": ["mom_12_1", "rev_1m", "lowvol_60"], "quantile": 0.2, "rebalance": "M"}}}}
```
"""


class QlibLsEngine(IsolatedEngine):
    name = "qlib_ls"
    role = "qlib"
    summary = "factor long/short (sophie-factor-research): ranked factors, a composite, a dollar-neutral quantile portfolio"
    equity_basis = "daily"
    native_split = False  # nothing is fitted (the composite): oos_start splits the reported metrics
    worker = WORKER
    setup_hint = "run quant_setup('install_qlib') first"

    @property
    def python(self) -> Path | None:
        return self.home.qlib_python if self.home else None

    def version(self) -> str:
        return f"qlib_ls-{self.package_version('pyqlib')}/{VERSION}"

    def guide(self) -> str:
        return GUIDE.format(defaults=", ".join(DEFAULT_FACTORS))

    def check(self, spec, ds) -> tuple[list[str], list[str]]:
        return check_params(spec.params, Path(ds.path), spec.start, spec.end, self.available())

    def run(self, spec, ds, workdir: Path) -> EngineResult:
        import pandas as pd

        job = job_for(spec.params, Path(ds.path), spec.start, spec.end, mode="backtest")
        self.run_worker(job, workdir, timeout=int(spec.params.get("timeout", 1800)))
        daily = pd.read_csv(workdir / "report.csv", index_col=0, parse_dates=True)
        result = json.loads((workdir / "result.json").read_text())
        return EngineResult(equity=daily["equity"].astype(float), trades=None, metrics=result.get("metrics", {}),
                            notes=result.get("notes", []), warnings=result.get("warnings", []))


def job_for(p: dict, root: Path, start, end, mode: str) -> dict:
    return {"mode": mode, "provider_uri": str(root), "market": p.get("market", "sp500"),
            "benchmark": p.get("benchmark", "SPY"), "start": start, "end": end,
            "factors": list(p.get("factors") or DEFAULT_FACTORS), "rebalance": p.get("rebalance", "M"),
            "lag": int(p.get("lag", 1)), "quantile": float(p.get("quantile", 0.2)),
            "cost_bps": float(p.get("cost_bps", 5)), "borrow_bps": float(p.get("borrow_bps", 50)),
            "account": float(p.get("account", 1_000_000)), "kernels": int(p.get("kernels", 1)),
            "horizons": p.get("horizons")}


def check_params(p: dict, root: Path, start, end, available=(True, ""), report: bool = False) -> tuple[list[str], list[str]]:
    """Errors and warnings for a qlib_ls spec (or a factor report) against a qlib folder."""
    errors, warns = [], []
    ok, why = available
    if not ok:
        errors.append(why)
    unknown = sorted(set(p) - KNOWN - ({"horizons"} if report else set()))
    if unknown:
        errors.append(f"unknown params {unknown}; see backtest_guide('qlib_ls')")
    build = {}
    try:
        build = json.loads((root / "sophie_build.json").read_text())
    except (OSError, ValueError):
        warns.append(f"{root} has no sophie_build.json: field checks skipped")
    have = set(build.get("fields", [])) if build else None
    names = list(p.get("factors") or DEFAULT_FACTORS)
    for n in names:
        if n not in FACTORS:
            errors.append(f"unknown factor {n!r}; factors: {', '.join(FACTORS)}")
        elif have is not None and set(FACTORS[n]["needs"]) - have:
            errors.append(f"factor {n} needs fields {sorted(set(FACTORS[n]['needs']) - have)}, which {root.name} lacks "
                          "(fundamentals come from the equity panel's EDGAR pass)")
    market = p.get("market", "sp500")
    if not (root / "instruments" / f"{market}.txt").is_file():
        errors.append(f"no market {market!r} in {root.name} (instruments/{market}.txt)")
    bench = str(p.get("benchmark", "SPY")).lower()
    if not (root / "features" / bench).is_dir():
        warns.append(f"benchmark {p.get('benchmark', 'SPY')} is not in {root.name}: no beta")
    if p.get("rebalance", "M") not in ("M", "W"):
        errors.append("rebalance must be M or W")
    q = float(p.get("quantile", 0.2))
    if not 0 < q <= 0.5:
        errors.append("quantile must be in (0, 0.5]")
    if int(p.get("lag", 1)) < 1:
        errors.append("lag must be at least 1 (trading at the signal's own close is look-ahead)")
    if not start or not end:
        errors.append("the spec needs start and end")
    if build and build.get("missing"):
        warns.append(f"survivors only: {sum(build['missing'].values())} index membership periods have no prices "
                     "(delisted stocks); results are flattered, the short leg most")
    return errors, warns
