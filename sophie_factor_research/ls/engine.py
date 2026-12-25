"""The `qlib_ls` engine: cross-sectional factor long/short on a qlib folder, registered in SOPHIE through the
`sophie_code.quant_engines` entry point. It runs out of process in qlib's environment (IsolatedEngine, as SOPHIE's
own `qlib` engine does); the worker (ls/worker/main.py) does the data loading and the math (ls/worker/lsmath.py).

Layers: factors from the registry (ls/worker/factors.py), clipped and ranked on each signal date, optionally
demeaned within sector, combined by a model: an equal-weight composite, an IC-weighted one (trailing ICs only) or
LightGBM retrained year by year (layer 2); eligibility = point-in-time index membership and the filters in
ls/worker/filters.py (layer 3); a quantile portfolio (optionally sector-neutral) or a cvxpy optimizer (layer 4); a
weights-based backtest with drift, costs and borrow, and a pass-gate checklist (layer 5).
"""

from __future__ import annotations

import json
from pathlib import Path

from sophie_code.quant.engines import EngineResult
from sophie_code.quant.engines.isolated import IsolatedEngine

from sophie_factor_research.ls.worker.factors import DEFAULT_ATTRIBUTION, DEFAULT_FACTORS, EXPOSURE_FACTORS, FACTOR_SETS, FACTORS
from sophie_factor_research.ls.worker.filters import FILTERS

WORKER = Path(__file__).resolve().parent / "worker" / "main.py"
KNOWN = {"market", "benchmark", "factors", "rebalance", "lag", "quantile", "cost_bps", "borrow_bps", "account",
         "kernels", "timeout", "filters", "neutralize", "model", "train_years", "ic_lookback", "seed", "builder",
         "sector_neutral", "optimizer", "attribution"}
MODELS = ("composite", "ic_weighted", "lgbm")
BUILDERS = ("quantile", "optimizer")
OPTIMIZER_KEYS = {"risk_aversion", "turnover_penalty", "gross", "max_weight", "max_beta", "max_sector", "lookback", "shrink",
                  "risk_model"}
RISK_MODELS = ("sample", "toraniko", *FACTOR_SETS)  # ls/worker/riskmodel.py:RISK_MODELS
FACTOR_DATA = "us_factors"  # the external factor returns (sophie_factor_research/external.py)
VERSION = 7  # bump when a change moves results (2: filters on; 3: gate on SOPHIE's OOS Sharpe; 4: exposures; 5: risk_aversion 200; 6: risk models + bias check; 7: factor attribution)

GUIDE = """## qlib_ls engine (factor long/short, sophie-factor-research)

Cross-sectional long/short on a qlib folder (role `qlib`), e.g. `sp500_qlib` from the equity panel. What it does,
layer by layer:
1. **Factors:** each name in `factors` is a qlib expression from the registry (`factor_report` lists them all),
   clipped at the 1st/99th percentile and ranked across stocks each day, signed so higher = expected better.
   `neutralize: "sector"` demeans each factor's ranks within its sector (the bet becomes "best in its sector").
2. **Model** (`model`): `composite` (default: equal-weight average of the signed ranks, nothing fitted);
   `ic_weighted` (weights = each factor's trailing mean rank IC over `ic_lookback` (36) finished windows, negative
   ones 0); `lgbm` (LightGBM retrained each year on the `train_years` (5) years before it, labels overlapping the
   test year purged; no score before the first full training window, so every traded score is out of sample).
3. **Filter:** index members on the signal date (the benchmark never) that pass every filter in `filters`:
   {filters}. Override a threshold (`{{"min_price": 10}}`) or turn one off (`{{"has_sector": false}}`).
4. **Portfolio** (`builder`): `quantile` (default: long the top `quantile`, short the bottom, equal weight, 1x each
   side; `sector_neutral: true` takes them within each sector) or `optimizer` (cvxpy: maximize the z-scored score
   minus risk_aversion (200) x annual variance minus turnover_penalty x turnover, with sum w = 0, gross <= 2, each name
   <= max_weight 2%, |beta| <= max_beta 0.05, each sector's net <= max_sector 5%; `optimizer: {{...}}` overrides).
   The variance comes from `optimizer.risk_model`: `sample` (default: the last `lookback` days' covariance, shrunk
   halfway to the diagonal) or `toraniko` (a Barra-style factor model, github.com/0xfdf/toraniko: daily market +
   sector + style factor returns from the folder's own size/momentum/volatility/reversal/ep/bm, covariance B F B' + D).
   Every optimizer run reports `risk_check`: the bias statistic of its model (std of each month's return over its
   forecast volatility; 1 = calibrated, above = risk under-forecast); with `toraniko` the sample model is graded on
   the same books too, so one run compares the two. With the `us_factors` dataset registered (factor_data_sync), a
   factor set is a risk model too: `capm`, `ff3`, `ff5_mom`, `aqr`, `jkp_themes` (each stock's betas to those daily
   factor returns over `lookback` days; covariance B F B' + D).
5. **Backtest:** signal at the close of the last trading day of each month (or week); trade `lag` day(s) later
   at the close; hold with drift; costs per side traded and borrow on the short leg. `metrics.gate` is the pass
   checklist: rank IC t > 2, out-of-sample Sharpe > 0.5, out-of-sample |beta| < 0.2, at least 3 years out of
   sample (needs `oos_start`); a study's kill criteria still decide.
6. **Attribution** (with `us_factors`): the book's daily return regressed on each factor set in `attribution`
   (default ["capm", "ff5_mom"]; `false` turns it off), whole run and out of sample: alpha a year with its
   Newey-West t, R2, each factor's beta, t and contribution a year. A warning when the market alone leaves an alpha
   (t >= 2) that the larger set explains away. Sets: {sets}. Each source's last day is in the dataset's description
   (datasets("describe", "us_factors")): a run past it is attributed over the days it covers.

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

Other markets: any qlib folder registered with `dataset_add(role="qlib")` works; set `market` and `benchmark` to
names in it. China A-shares (the community `cn_qlib` folder, chenditc/investment_data): `market` csi300 / csi500 /
csi800, `benchmark` "SH000300"; membership is point in time and keeps delisted stocks. Only price factors (no
fundamentals or sectors there, so no `neutralize`, `sector_neutral`, `has_sector` or `optimizer`). Its `$volume` is
in lots of 100 shares, so `$close * $volume` is in hundreds of yuan: `min_dollar_vol` 500000 means 50 million yuan a
day. Costs are higher (stamp duty 5 bp on sells, about `cost_bps` 15) and single-stock shorting is mostly
unavailable since 2024 (securities refinancing suspended): read the short leg as a research spread, the long leg
against the benchmark (an index-futures hedge) as the tradable part.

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
        filt = "; ".join(f"`{n}` {f['op']} {f['default']} ({f['about']})" for n, f in FILTERS.items())
        sets = "; ".join(f"`{n}` {fs['about']}" for n, fs in FACTOR_SETS.items())
        return GUIDE.format(defaults=", ".join(DEFAULT_FACTORS), filters=filt, sets=sets)

    def check(self, spec, ds) -> tuple[list[str], list[str]]:
        return check_params(spec.params, Path(ds.path), spec.start, spec.end, self.available(), oos_start=spec.oos_start,
                            factor_data=self.factor_data() is not None)

    def factor_data(self) -> str | None:
        """The us_factors Parquet's path when the dataset is registered, else None."""
        if not self.home:
            return None
        from sophie_code.quant import datasets

        try:
            return datasets.get(self.home, FACTOR_DATA).path
        except Exception:  # noqa: BLE001 - not registered (or the registry is unreadable): no attribution
            return None

    def run(self, spec, ds, workdir: Path) -> EngineResult:
        import pandas as pd

        job = job_for(spec.params, Path(ds.path), spec.start, spec.end, mode="backtest", oos_start=spec.oos_start)
        job["exposure_factors"] = exposure_factors(Path(ds.path))
        job["factor_returns"] = self.factor_data()
        att = spec.params.get("attribution", DEFAULT_ATTRIBUTION)
        job["attribution"] = list(att) if att and job["factor_returns"] else []
        self.run_worker(job, workdir, timeout=int(spec.params.get("timeout", 1800)))
        daily = pd.read_csv(workdir / "report.csv", index_col=0, parse_dates=True)
        result = json.loads((workdir / "result.json").read_text())
        equity = daily["equity"].astype(float)
        if spec.oos_start and result.get("metrics", {}).get("gate"):
            rescore_gate(result["metrics"]["gate"], equity, spec.oos_start)
        return EngineResult(equity=equity, trades=None, metrics=result.get("metrics", {}),
                            notes=result.get("notes", []), warnings=result.get("warnings", []))


def exposure_factors(root: Path) -> list[str]:
    """The style factors (EXPOSURE_FACTORS) whose fields this qlib folder has."""
    try:
        have = set(json.loads((root / "sophie_build.json").read_text()).get("fields", []))
    except (OSError, ValueError):
        return []
    return [f for f in EXPOSURE_FACTORS if set(FACTORS[f]["needs"]) <= have]


def rescore_gate(gate: dict, equity, oos_start: str) -> dict:
    """The gate's out-of-sample Sharpe from SOPHIE's own split (runner.split_metrics), so it is the same number the
    record and the kill criteria show; the worker's simple estimate is replaced, and the verdict recomputed."""
    from sophie_code.quant.runner import split_metrics

    _, oos = split_metrics(equity, None, oos_start)
    ops = {">": lambda a, b: a > b, "<": lambda a, b: a < b, ">=": lambda a, b: a >= b}
    for c in gate.get("checks", []):
        if c.get("metric") == "oos_sharpe":
            c["value"] = oos.get("sharpe")
        if "op" in c:
            c["pass"] = c["value"] is not None and ops[c["op"]](c["value"], c["target"])
    gate["pass"] = all(c["pass"] for c in gate.get("checks", []))
    return gate


def has_sectors(root: Path) -> bool:
    """Whether the qlib folder has a `$sector` field (the panel's does; a downloaded China folder does not)."""
    try:
        return "sector" in json.loads((root / "sophie_build.json").read_text()).get("fields", [])
    except (OSError, ValueError):
        return any((d / "sector.day.bin").is_file() for d in (root / "features").iterdir()) if (root / "features").is_dir() else False


def job_for(p: dict, root: Path, start, end, mode: str, oos_start=None) -> dict:
    filters = dict(p.get("filters") or {})
    if not has_sectors(root):
        filters.setdefault("has_sector", False)  # no sectors to require
    return {"mode": mode, "provider_uri": str(root), "market": p.get("market", "sp500"), "oos_start": oos_start,
            "filters": filters, "neutralize": p.get("neutralize", "none"),
            "model": p.get("model", "composite"), "train_years": int(p.get("train_years", 5)),
            "ic_lookback": int(p.get("ic_lookback", 36)), "seed": int(p.get("seed", 0)),
            "builder": p.get("builder", "quantile"), "sector_neutral": bool(p.get("sector_neutral", False)),
            "optimizer": p.get("optimizer") or {},
            "benchmark": p.get("benchmark", "SPY"), "start": start, "end": end,
            "factors": list(p.get("factors") or DEFAULT_FACTORS), "rebalance": p.get("rebalance", "M"),
            "lag": int(p.get("lag", 1)), "quantile": float(p.get("quantile", 0.2)),
            "cost_bps": float(p.get("cost_bps", 5)), "borrow_bps": float(p.get("borrow_bps", 50)),
            "account": float(p.get("account", 1_000_000)), "kernels": int(p.get("kernels", 1)),
            "horizons": p.get("horizons")}


def check_params(p: dict, root: Path, start, end, available=(True, ""), report: bool = False,
                 oos_start=None, factor_data: bool | None = None) -> tuple[list[str], list[str]]:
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
    if p.get("model", "composite") not in MODELS:
        errors.append(f"model must be one of {MODELS}")
    if p.get("builder", "quantile") not in BUILDERS:
        errors.append(f"builder must be one of {BUILDERS}")
    if p.get("neutralize", "none") not in ("none", "sector"):
        errors.append('neutralize must be "none" or "sector"')
    if not has_sectors(root):
        used = [k for k, on in (("neutralize", p.get("neutralize", "none") == "sector"),
                                ("sector_neutral", bool(p.get("sector_neutral"))),
                                ("builder optimizer", p.get("builder") == "optimizer"),
                                ("has_sector", bool((p.get("filters") or {}).get("has_sector")))) if on]
        if used:
            errors.append(f"{root.name} has no $sector field, which {', '.join(used)} needs")
        else:
            warns.append(f"{root.name} has no sectors: the has_sector filter is off")
    bad_f = sorted(set(p.get("filters") or {}) - set(FILTERS))
    if bad_f:
        errors.append(f"unknown filters {bad_f}; filters: {', '.join(FILTERS)}")
    bad_o = sorted(set(p.get("optimizer") or {}) - OPTIMIZER_KEYS)
    if bad_o:
        errors.append(f"unknown optimizer settings {bad_o}; settings: {', '.join(sorted(OPTIMIZER_KEYS))}")
    rm = (p.get("optimizer") or {}).get("risk_model", "sample")
    if rm not in RISK_MODELS:
        errors.append(f"optimizer risk_model must be one of {RISK_MODELS}")
    elif rm != "sample" and p.get("builder") != "optimizer":
        warns.append(f"risk_model {rm} is used only by builder optimizer")
    elif rm == "toraniko" and have is not None and not exposure_factors(root):
        errors.append(f"risk_model toraniko needs style factors ({', '.join(EXPOSURE_FACTORS)}); {root.name} has fields for none")
    if rm in FACTOR_SETS and factor_data is False:
        errors.append(f"risk_model {rm} needs the {FACTOR_DATA} dataset: run factor_data_sync first")
    att = p.get("attribution", DEFAULT_ATTRIBUTION)
    if att not in (False, None) and (not isinstance(att, list) or set(att) - set(FACTOR_SETS)):
        errors.append(f"attribution must be false or a list of factor sets: {', '.join(FACTOR_SETS)}")
    elif att and factor_data is False and "attribution" in p:
        warns.append(f"no {FACTOR_DATA} dataset: no attribution (factor_data_sync builds it)")
    from sophie_factor_research.ls.worker.filters import resolve

    wants_sector = (p.get("neutralize") == "sector" or p.get("sector_neutral") or p.get("builder") == "optimizer"
                    or "has_sector" in resolve(p.get("filters")))
    if have is not None:
        missing = {f for n in resolve(p.get("filters")) for f in FILTERS[n]["needs"]} - have
        if wants_sector and "sector" not in have:
            missing.add("sector")
        if missing:
            errors.append(f"{root.name} lacks fields {sorted(missing)} that the filters / sector options need "
                          "(turn the filter off, or rebuild the qlib folder from the equity panel)")
    if p.get("model") == "lgbm" and start and end and int(str(end)[:4]) - int(str(start)[:4]) <= int(p.get("train_years", 5)):
        errors.append(f"model lgbm needs more than train_years ({p.get('train_years', 5)}) years between start and end")
    if p.get("model") == "lgbm" and oos_start and start and int(str(oos_start)[:4]) - int(str(start)[:4]) < int(p.get("train_years", 5)):
        warns.append("lgbm: the first training window reaches past oos_start; its scores are out of sample anyway "
                     "(walk-forward), but the in-sample stretch has no trades")
    if not report and not oos_start:
        warns.append("no oos_start: the pass gate's out-of-sample checks cannot pass")
    if int(p.get("lag", 1)) < 1:
        errors.append("lag must be at least 1 (trading at the signal's own close is look-ahead)")
    if not start or not end:
        errors.append("the spec needs start and end")
    if build and build.get("missing"):
        warns.append(f"survivors only: {sum(build['missing'].values())} index membership periods have no prices "
                     "(delisted stocks); results are flattered, the short leg most")
    return errors, warns
