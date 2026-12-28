"""Factor strategies: SOPHIE's shared study record (sophie_code.quant.study) for a qlib_ls strategy, stamped
kind "factor", and its STRATEGY.md.

A strategy is set up before it is tested (hypothesis, kill criteria, a base qlib_ls spec, variants, a holdout
start), run in-sample (every variant to the day before the holdout, plus a factor report on the same dates),
then held out ONCE, and accepted or rejected by the kill criteria. STRATEGY.md is regenerated from
strategy.json and the stored runs after every stage: every number comes from a stored run, its id beside it.

LAYERS holds the plain-English text of each layer, written once and used by the record, the tool replies and
the viewer's Factors tab.
"""

from __future__ import annotations

import json
from pathlib import Path

from sophie_code.quant import study as _core
from sophie_code.quant.study import StudyError  # noqa: F401 - part of this module's API

FALLBACK = "factor/strategies"

# (key, title, what this layer does, in a sentence or two). The viewer's strip shows them in this order.
LAYERS: list[tuple[str, str, str]] = [
    ("data", "Data", "The point-in-time S&P 500 panel: prices adjusted for splits and dividends, index membership "
     "as it was on each date, sectors, and fundamentals usable only from the day after they were filed. Cleaning "
     "drops bad prints, stale prices and reused tickers. Survivors only: delisted stocks are missing."),
    ("factors", "Factors", "Each factor is a formula on that data (a 12-month return, a volatility, a ratio), "
     "clipped at the 1st and 99th percentile and ranked across stocks every day, signed so that a higher rank is "
     "expected to do better."),
    ("model", "Model", "The factors' signed ranks are averaged with equal weights into one score per stock and "
     "day. Nothing is fitted, so the score learns nothing from the test period; choosing the factors is still a "
     "choice, which is what the holdout guards against."),
    ("filter", "Filter", "Only stocks in the index on the signal date can be held (the benchmark never is), and only those "
     "that pass the filters: a price of at least $5, at least $20M traded a day, a full year of history, a known "
     "sector. Each filter's exclusions are counted, so you can see what the universe lost."),
    ("portfolio", "Portfolio", "Long the stocks with the top scores, short the bottom ones, equal weight, the same "
     "dollars on each side (dollar-neutral), so the market's move largely cancels out."),
    ("backtest", "Backtest", "The score is read at the close of the last trading day of each month; the portfolio "
     "trades a day later at the close and is held, drifting, until the next trade. Every dollar traded pays the "
     "cost per side, and the short side pays a yearly borrow fee."),
    ("paper", "Paper trading", "Not built yet: the same steps run every day on fresh data, with orders sent to a "
     "paper account and compared with the backtest."),
]
LAYER_TEXT = {k: t for k, _, t in LAYERS}
# The Data layer's text when a strategy runs on another qlib folder than the equity panel's (a downloaded China
# A-share folder, say): what the record can say without the panel's manifest. The dataset's own description follows.
OTHER_DATA = ("A qlib folder registered as a dataset, not SOPHIE's S&P 500 panel: its prices, index membership and "
              "fields are as its source built them, and the panel's cleaning checks did not run on it.")


class FactorStrategy(_core.Study):
    KIND = "factor"


def root(settings) -> Path:
    """The open project's strategies/ folder, else SOPHIE_HOME/factor/strategies/."""
    return _core.root(settings, FALLBACK)


def strategy_dirs(home: Path):
    return _core.study_dirs(home, FALLBACK, FactorStrategy.KIND)


def study_rows(home: Path, project: str = "") -> list[dict]:
    return _core.study_rows(home, FALLBACK, FactorStrategy.KIND, project)


# ---- STRATEGY.md ------------------------------------------------------------------------------------------------

RESULT_COLS = [("ic_mean", "rank IC", "{:.3f}"), ("ic_t", "IC t", "{:.2f}"), ("q5_minus_q1", "Q5-Q1", "{:.2%}"),
               ("long_leg_ann", "long leg", "{:.1%}"), ("short_leg_ann", "short leg", "{:.1%}"), ("beta", "beta", "{:.2f}"),
               ("cagr", "CAGR", "{:.1%}"), ("sharpe", "Sharpe", "{:.2f}"), ("psr", "PSR", "{:.2f}"),
               ("max_drawdown", "max DD", "{:.1%}"), ("avg_turnover", "turnover", "{:.2f}")]
OOS_COLS = [("cagr", "CAGR", "{:.1%}"), ("total_return", "total", "{:.1%}"), ("sharpe", "Sharpe", "{:.2f}"),
            ("psr", "PSR", "{:.2f}"), ("max_drawdown", "max DD", "{:.1%}"), ("ann_vol", "vol", "{:.1%}")]


def _fmt(v, f):
    try:
        return f.format(v) if v is not None else "-"
    except (TypeError, ValueError):
        return str(v)


def _table(cols, rows: list[tuple[str, str, dict]]) -> list[str]:
    out = ["| variant | run | " + " | ".join(c[1] for c in cols) + " |", "|" + "---|" * (len(cols) + 2)]
    for label, rid, m in rows:
        out.append(f"| {label} | `{rid}` | " + " | ".join(_fmt(m.get(k), f) for k, _, f in cols) + " |")
    return out


def panel_manifest(home) -> dict | None:
    """The equity panel's manifest (counts, cleaning), if the panel was built."""
    from sophie_factor_research.panel import MANIFEST_NAME, paths

    f = paths(Path(home.data_dir))[1] / MANIFEST_NAME
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def on_panel(st) -> bool:
    """Whether the strategy runs on the equity panel's qlib folder (so the panel's manifest describes its data)."""
    from sophie_factor_research.panel import QLIB_NAME

    return (st.data.get("base") or {}).get("data", QLIB_NAME) == QLIB_NAME


def render(st: FactorStrategy, store, manifest: dict | None = None, report: dict | None = None,
           data_about: str = "") -> str:
    """STRATEGY.md from the record, the stored runs, the panel manifest (only for a strategy on the panel) and the
    in-sample factor report; `data_about` is the dataset's description for a strategy on another qlib folder."""
    from sophie_factor_research.ls.worker.factors import FACTORS

    d = st.data
    base = d["base"]
    p = base.get("params", {})
    runs = {v: store.get(rid) for v, rid in (d["runs"].get("in_sample") or {}).items()}
    hold = d["runs"].get("holdout") or {}
    hold_run = store.get(hold["run_id"]) if hold.get("run_id") else None
    verdict = d.get("verdict")
    lines = [f"# {d['name']}", "", f"Factor long/short strategy (qlib_ls) · stage **{d['status']}** · data `{base['data']}` "
             f"{base['start']} to {base['end']} · holdout from {d['holdout_start']} · updated {d.get('updated', '')}", ""]
    # 1 summary
    lines.append("## Summary")
    if verdict:
        oos = hold.get("out_of_sample") or {}
        lines.append(f"**{'Accepted' if verdict['pass'] else 'Rejected'}** on the holdout (variant `{hold['variant']}`, run "
                     f"`{hold['run_id']}`): out of sample CAGR {_fmt(oos.get('cagr'), '{:.1%}')}, Sharpe "
                     f"{_fmt(oos.get('sharpe'), '{:.2f}')}, max drawdown {_fmt(oos.get('max_drawdown'), '{:.1%}')}, after costs.")
    elif runs:
        lines.append(f"In-sample only ({len(runs)} variant(s) to {st.in_sample_end}); the holdout has not run. "
                     "Nothing here is out of sample yet.")
    else:
        lines.append("Set up; nothing has run yet.")
    lines += ["", "## Hypothesis", d["hypothesis"], "", "## Kill criteria (on the holdout's out-of-sample numbers)"]
    lines += [f"- {k['metric']} {k['op']} {k.get('value', k.get('vs'))}" for k in d["kill"]]
    # 2 data
    if on_panel(st):
        lines += ["", "## Data", LAYER_TEXT["data"]]
    else:
        lines += ["", "## Data", OTHER_DATA + f" Dataset `{d['base'].get('data')}`" + (f": {data_about}" if data_about else ".")]
        manifest = None
    if manifest:
        c = manifest.get("counts", {})
        lines.append(f"Panel `{manifest.get('hash')}` built {manifest.get('built_at')}: {c.get('symbols_with_prices')} symbols "
                     f"with prices, {c.get('first_date')} to {c.get('last_date')}; {c.get('members')} index members, "
                     f"{c.get('members_without_prices')} without prices (delisted); fundamentals for "
                     f"{c.get('symbols_with_fundamentals')} symbols.")
        touched = [f"{r['name']} {r['action']} {r['rows']:,}" for part in (manifest.get("checks") or {}).values()
                   for r in part if r.get("rows")]
        if touched:
            lines.append("Cleaning: " + "; ".join(touched) + ".")
    # 3 factors
    factors = list(p.get("factors") or [])
    lines += ["", "## Factors", LAYER_TEXT["factors"], ""]
    lines += [f"- `{n}` ({'+' if FACTORS[n]['sign'] > 0 else '-'}): {FACTORS[n]['about']}. `{FACTORS[n]['expr']}`"
              for n in factors if n in FACTORS]
    if report:
        lines += ["", f"Single-factor research, in-sample ({report['start']} to {report['end']}, report `{report.get('id', '')}`):", "",
                  "| factor | rank IC | IC t | hit | Q5-Q1 | autocorr |", "|---|---|---|---|---|---|"]
        for n, r in report["factors"].items():
            lines.append(f"| {n} | {_fmt(r['ic_mean'], '{:.3f}')} | {_fmt(r['ic_t'], '{:.2f}')} | {_fmt(r['ic_hit'], '{:.0%}')} "
                         f"| {_fmt(r['q5_minus_q1'], '{:.2%}')} | {_fmt(r['rank_autocorr'], '{:.2f}')} |")
    # 4-6 model, filter, portfolio, costs: the base spec's choices, then what the focus run measured
    from sophie_factor_research.ls.worker.filters import FILTERS, resolve

    focus = hold_run or next((r for r in runs.values() if r), None)
    fm = (focus or {}).get("metrics", {})
    model = p.get("model", "composite")
    lines += ["", "## Model", LAYER_TEXT["model"], "", f"Model `{model}`" + {
        "composite": ": the equal-weight average of the signed ranks.",
        "ic_weighted": f": factors weighted by their trailing mean rank IC over {p.get('ic_lookback', 36)} finished windows.",
        "lgbm": f": LightGBM retrained each year on the {p.get('train_years', 5)} years before it, overlapping labels purged; "
                "every traded score is out of sample.",
    }.get(model, ".") + (" Each factor's ranks are demeaned within sector first." if p.get("neutralize") == "sector" else "")]
    if fm.get("feature_importance"):
        lines.append("Feature importance (mean gain share over the retrains): " + ", ".join(
            f"{k} {v:.0%}" for k, v in sorted(fm["feature_importance"].items(), key=lambda kv: -kv[1])) + ".")
    if fm.get("factor_weights_mean"):
        lines.append("Mean IC weights: " + ", ".join(f"{k} {v:.0%}" for k, v in fm["factor_weights_mean"].items()) + ".")
    active = resolve(p.get("filters"))
    lines += ["", "## Filter", LAYER_TEXT["filter"] + f" Market `{p.get('market', 'sp500')}`.", ""]
    lines += [f"- `{n}` {FILTERS[n]['op']} {v}: {FILTERS[n]['about']}" for n, v in active.items()] or ["- no filters"]
    if fm.get("eligible_avg") is not None:
        lines.append(f"About {fm['eligible_avg']:.0f} stocks eligible per rebalance; mean excluded by each filter (among "
                     "index members): " + ", ".join(f"{k} {v:.0f}" for k, v in (fm.get("filter_excluded_avg") or {}).items()) + ".")
    builder = p.get("builder", "quantile")
    lines += ["", "## Portfolio", LAYER_TEXT["portfolio"] + (
        f" Builder `quantile`: top and bottom {float(p.get('quantile', 0.2)):.0%}" + (", within each sector." if p.get("sector_neutral") else ".")
        if builder == "quantile" else
        " Builder `optimizer` (cvxpy): the score against annual variance and turnover, dollar-neutral, with limits on "
        "gross, each name, beta and each sector's net; variance from the "
        f"{(p.get('optimizer') or {}).get('risk_model', 'sample')} risk model.")]
    if fm.get("optimizer"):
        o = fm["optimizer"]
        lines.append(f"Optimizer: {o['solves']} solves, {o['fallbacks']} fallbacks to quantile weights, about "
                     f"{_fmt(o.get('avg_names'), '{:.0f}')} names; share of rebalances each limit was binding: " +
                     ", ".join(f"{k} {_fmt(v, '{:.0%}')}" for k, v in (o.get("binding_share") or {}).items()) + ".")
    if fm.get("exposures"):
        ex = sorted(fm["exposures"].items(), key=lambda kv: -abs(kv[1]))
        lines.append("What the book bets on (style exposures: the long basket's mean rank minus the short basket's, -1..1; "
                     "+ = higher values of the factor, so size below 0 = smaller stocks): "
                     + ", ".join(f"{f} {v:+.2f}" for f, v in ex)
                     + ("; out of sample: " + ", ".join(f"{f} {v:+.2f}" for f, v in sorted(fm['exposures_oos'].items(), key=lambda kv: -abs(kv[1])))
                        if fm.get("exposures_oos") else "") + f" (run `{focus['run_id']}`).")
    lines += ["", "## Costs and execution", LAYER_TEXT["backtest"] + f" Rebalance {p.get('rebalance', 'M')}, lag {p.get('lag', 1)} "
              f"day(s), {p.get('cost_bps', 5)} bp per side, borrow {p.get('borrow_bps', 50)} bp a year."]
    # 7 results
    lines += ["", f"## Results in-sample (to {st.in_sample_end})"]
    if runs:
        lines += [""] + _table(RESULT_COLS, [(v, r["run_id"], r["metrics"]) for v, r in runs.items() if r])
        lines.append("")
        lines.append("Legs are each basket's own annual return: the book earns long minus short.")
    else:
        lines.append("Not run yet.")
    wf = d["runs"].get("walk_forward")
    if wf:
        lines += ["", f"## Walk-forward (variant `{wf.get('variant')}`, before the holdout)", "",
                  "| train | test | best settings | IS Sharpe | OOS Sharpe | run |", "|---|---|---|---|---|---|"]
        lines += [f"| {w['train']} | {w['test']} | {w['best_params']} | {_fmt(w['is_sharpe'], '{:.2f}')} | "
                  f"{_fmt(w['oos_sharpe'], '{:.2f}')} | `{w.get('run_id') or '-'}` |" for w in wf["windows"]]
        o = wf.get("oos") or {}
        lines.append(f"\nStitched out of sample: total {_fmt(o.get('total_return'), '{:.1%}')}, vol {_fmt(o.get('ann_vol'), '{:.1%}')}; "
                     f"{(wf.get('stable') or {}).get('distinct_winners')} distinct winner(s) in {(wf.get('stable') or {}).get('windows')} windows.")
    lines += ["", "## Holdout"]
    if hold_run:
        lines += ["", "Whole period (in-sample and holdout together):", ""] + _table(RESULT_COLS, [(hold["variant"], hold["run_id"], hold_run["metrics"])])
        lines += ["", f"Out of sample only (from {d['holdout_start']}):", ""] + _table(OOS_COLS, [(hold["variant"], hold["run_id"], hold.get("out_of_sample") or {})])
        lines += ["", "| criterion | value | target | pass |", "|---|---|---|---|"]
        lines += [f"| {c['criterion']} | {_fmt(c['value'], '{:.3f}')} | {_fmt(c['target'], '{:.3f}')} | {'yes' if c['pass'] else 'no'} |"
                  for c in verdict["criteria"]]
        g = (hold_run.get("metrics") or {}).get("gate")
        sel = d.get("selection")
        if sel and sel.get("dsr_in_sample") is not None:
            lines += ["", f"Selection: `{sel['variant']}` was the best of {sel['n_trials']} trial(s) in-sample; its Deflated "
                      f"Sharpe over the in-sample days is {sel['dsr_in_sample']:.2f}"
                      + (" (under 0.95: picking the best of that many could produce this by chance)." if sel["dsr_in_sample"] < 0.95
                         else " (above 0.95: unlikely to be the luck of the choice).")]
        if g:
            lines += ["", f"Pass gate ({'passed' if g['pass'] else 'not passed'}; a reading aid, the kill criteria decide):", "",
                      "| check | value | pass | asks |", "|---|---|---|---|"]
            lines += [f"| {c['check']} | {_fmt(c['value'], '{:.3f}')} | {'yes' if c['pass'] else 'no'} | {c['about']} |" for c in g["checks"]]
    else:
        lines.append("Not run: it runs once, with one variant chosen from the in-sample results.")
    # 8 caveats
    warns = []
    for r in [*runs.values(), hold_run]:
        for w in (r or {}).get("warnings", []):
            if w not in warns:
                warns.append(w)
    lines += ["", "## Warnings and caveats"] + ([f"- {w}" for w in warns] or ["- none recorded"])
    ex = d.get("explanations") or {}
    lines += ["", "## NotebookLM explanations"]
    if ex:
        for kind in ("briefing", "critique", "audio"):
            e = ex.get(kind)
            if e:
                lines.append(f"- {kind}: `{e['file']}` (saved {e['saved']})")
        brief = ex.get("briefing")
        if brief and Path(brief["file"]).is_file():
            lines += ["", "### Briefing (NotebookLM, from EXPLAIN.md)", "", Path(brief["file"]).read_text(encoding="utf-8").strip()]
    else:
        lines.append("None yet: factor_strategy(action='explain') writes the NotebookLM source and the steps.")
    lines += ["", "## Paper trading", LAYER_TEXT["paper"], "", "## Changelog"] + [f"- {c}" for c in d.get("changelog", [])]
    return "\n".join(lines) + "\n"


def selection(st: FactorStrategy, store) -> dict | None:
    """How much luck the in-sample choice could hold: the chosen variant's Deflated Sharpe (Bailey & Lopez de Prado)
    over its in-sample days, deflated by the number of trials (every in-sample variant, plus each setting of the
    walk-forward grid) and the dispersion of the variants' Sharpe ratios. Under 0.95, the best in-sample variant's
    edge is within what picking the best of that many could produce by chance."""
    import numpy as np

    from sophie_code.quant.metrics import dsr

    hold = st.data["runs"].get("holdout") or {}
    ins = st.data["runs"].get("in_sample") or {}
    if not hold.get("variant") or hold["variant"] not in ins or not hasattr(store, "equity"):
        return None
    rets = {}
    for v, rid in ins.items():
        eq = store.equity(rid)
        if eq is None or not len(eq):
            continue
        s = eq.iloc[:, 0] if hasattr(eq, "columns") else eq
        rets[v] = s.astype(float).pct_change().dropna()
    chosen = rets.get(hold["variant"])
    if chosen is None or len(chosen) < 60:
        return None
    sharpes = {v: float(r.mean() / r.std()) for v, r in rets.items() if r.std()}
    grid = st.data.get("grid") or {}
    n_grid = int(np.prod([len(v) for v in grid.values()])) if grid and st.data["runs"].get("walk_forward") else 0
    n_trials = max(1, len(rets) + n_grid)
    sr_std = float(np.std(list(sharpes.values()), ddof=1)) if len(sharpes) > 1 else None
    value = dsr(chosen, n_trials=n_trials, sr_std=sr_std)
    return {"variant": hold["variant"], "n_trials": n_trials, "sr_std_per_day": sr_std, "dsr_in_sample": value,
            "annual_sharpe_in_sample": {v: s * np.sqrt(252) for v, s in sharpes.items()}}


def write_record(st: FactorStrategy, home, store) -> Path:
    rep = None
    rid = st.data.get("factor_report")
    if rid:
        f = Path(home.root) / "factor_reports" / rid / "report.json"
        if f.is_file():
            rep = {**json.loads(f.read_text()), "id": rid}
    about = ""
    if not on_panel(st):
        from sophie_code.quant import datasets

        try:
            about = datasets.get(home, st.data["base"]["data"]).description
        except Exception:  # noqa: BLE001 - an unregistered dataset still gets a record
            about = ""
    text = render(st, store, panel_manifest(home), rep, data_about=about)
    from sophie_code.core.files import atomic_write

    return atomic_write(st.folder / "STRATEGY.md", text)
