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
    ("filter", "Filter", "Only stocks in the index on the signal date can be held; the benchmark never is."),
    ("portfolio", "Portfolio", "Long the stocks with the top scores, short the bottom ones, equal weight, the same "
     "dollars on each side (dollar-neutral), so the market's move largely cancels out."),
    ("backtest", "Backtest", "The score is read at the close of the last trading day of each month; the portfolio "
     "trades a day later at the close and is held, drifting, until the next trade. Every dollar traded pays the "
     "cost per side, and the short side pays a yearly borrow fee."),
    ("paper", "Paper trading", "Not built yet: the same steps run every day on fresh data, with orders sent to a "
     "paper account and compared with the backtest."),
]
LAYER_TEXT = {k: t for k, _, t in LAYERS}


class FactorStrategy(_core.Study):
    KIND = "factor"


def root(settings) -> Path:
    """The open project's strategies/ folder, else SOPHIE_HOME/factor/strategies/."""
    return _core.root(settings, FALLBACK)


def strategy_dirs(home: Path):
    return _core.study_dirs(home, FALLBACK, FactorStrategy.KIND)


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


def render(st: FactorStrategy, store, manifest: dict | None = None, report: dict | None = None) -> str:
    """STRATEGY.md from the record, the stored runs, the panel manifest and the in-sample factor report."""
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
    lines += ["", "## Data", LAYER_TEXT["data"]]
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
    # 4-6 model, filter, portfolio, costs
    lines += ["", "## Model", LAYER_TEXT["model"], "", "## Filter", LAYER_TEXT["filter"] + f" Market `{p.get('market', 'sp500')}`.",
              "", "## Portfolio", LAYER_TEXT["portfolio"] + f" Top and bottom {float(p.get('quantile', 0.2)):.0%}.",
              "", "## Costs and execution", LAYER_TEXT["backtest"] + f" Rebalance {p.get('rebalance', 'M')}, lag {p.get('lag', 1)} "
              f"day(s), {p.get('cost_bps', 5)} bp per side, borrow {p.get('borrow_bps', 50)} bp a year."]
    # 7 results
    lines += ["", f"## Results in-sample (to {st.in_sample_end})"]
    if runs:
        lines += [""] + _table(RESULT_COLS, [(v, r["run_id"], r["metrics"]) for v, r in runs.items() if r])
        lines.append("")
        lines.append("Legs are each basket's own annual return: the book earns long minus short.")
    else:
        lines.append("Not run yet.")
    lines += ["", "## Holdout"]
    if hold_run:
        lines += ["", "Whole period (in-sample and holdout together):", ""] + _table(RESULT_COLS, [(hold["variant"], hold["run_id"], hold_run["metrics"])])
        lines += ["", f"Out of sample only (from {d['holdout_start']}):", ""] + _table(OOS_COLS, [(hold["variant"], hold["run_id"], hold.get("out_of_sample") or {})])
        lines += ["", "| criterion | value | target | pass |", "|---|---|---|---|"]
        lines += [f"| {c['criterion']} | {_fmt(c['value'], '{:.3f}')} | {_fmt(c['target'], '{:.3f}')} | {'yes' if c['pass'] else 'no'} |"
                  for c in verdict["criteria"]]
    else:
        lines.append("Not run: it runs once, with one variant chosen from the in-sample results.")
    # 8 caveats
    warns = []
    for r in [*runs.values(), hold_run]:
        for w in (r or {}).get("warnings", []):
            if w not in warns:
                warns.append(w)
    lines += ["", "## Warnings and caveats"] + ([f"- {w}" for w in warns] or ["- none recorded"])
    lines += ["", "## Paper trading", LAYER_TEXT["paper"], "", "## Changelog"] + [f"- {c}" for c in d.get("changelog", [])]
    return "\n".join(lines) + "\n"


def write_record(st: FactorStrategy, home, store) -> Path:
    rep = None
    rid = st.data.get("factor_report")
    if rid:
        f = Path(home.root) / "factor_reports" / rid / "report.json"
        if f.is_file():
            rep = {**json.loads(f.read_text()), "id": rid}
    text = render(st, store, panel_manifest(home), rep)
    from sophie_code.core.files import atomic_write

    return atomic_write(st.folder / "STRATEGY.md", text)
