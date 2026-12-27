"""The viewer's Factors tab (`sophie_code.viewer_tabs` entry point): factor strategies across every project, each
as a strip of its layers (Data -> Factors -> Model -> Filter -> Portfolio -> Backtest -> Paper) with a panel per
layer: what it does (strategy.LAYERS, the same text as the record), its numbers and charts, its warnings; and the
full STRATEGY.md. Read-only: everything comes from strategy.json, the stored runs' files and the panel manifest.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

ID_RE = re.compile(r"^(_|[a-z0-9][a-z0-9_\-]*)/[a-z0-9][a-z0-9_\-]{0,47}$")
RUN_RE = re.compile(r"^[0-9a-f]{12}$")
MAX_POINTS = 400


def _csv(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _num(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x and abs(x) != float("inf") else None


class _Rec:  # strategy.json's dict where strategy.on_panel wants a record
    def __init__(self, data: dict) -> None:
        self.data = data


def _dataset_about(home: Path, name: str | None) -> str | None:
    """A registered dataset's description, read from SOPHIE's dataset registry (None if it is not there)."""
    try:
        reg = json.loads((Path(home) / "quant" / "datasets.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    entry = (reg.get("datasets", reg) if isinstance(reg, dict) else {}).get(name or "")
    return entry.get("description") if isinstance(entry, dict) else None


def _manifest(home: Path) -> dict | None:
    """The equity panel's manifest, found through the sp500_bars dataset's status file."""
    try:
        reg = json.loads((Path(home) / "quant" / "datasets.json").read_text(encoding="utf-8"))
        status = (reg.get("sp500_bars") or {}).get("status")
        return json.loads(Path(status).read_text(encoding="utf-8")) if status else None
    except (OSError, ValueError, TypeError):
        return None


def run_detail(home: Path, run_id: str) -> dict:
    """A qlib_ls run's own files: equity and legs (downsampled), rank IC per period, quintiles, per-rebalance counts."""
    folder = Path(home) / "quant" / "runs" / run_id
    daily = _csv(folder / "report.csv")
    step = max(1, len(daily) // MAX_POINTS)
    eq, long_, short_, bench = [], [], [], []
    cl = cs = cb = 1.0
    for i, r in enumerate(daily):
        cl *= 1 + (_num(r.get("long_ret")) or 0.0)
        cs *= 1 + (_num(r.get("short_ret")) or 0.0)
        cb *= 1 + (_num(r.get("bench")) or 0.0)
        if i % step == 0 or i == len(daily) - 1:
            d = r.get("date") or r.get("") or next(iter(r.values()))
            eq.append([d[:10], _num(r.get("equity"))])
            long_.append([d[:10], cl])
            short_.append([d[:10], cs])
            bench.append([d[:10], cb])
    ic = [[(r.get("") or next(iter(r.values())))[:10], _num(r.get("rank_ic"))] for r in _csv(folder / "ic.csv")]
    q = _csv(folder / "quantiles.csv")
    quint = {}
    if q:
        for col in [c for c in q[0] if c.startswith("Q")]:
            vals = [x for x in (_num(r[col]) for r in q) if x is not None]
            quint[col] = sum(vals) / len(vals) if vals else None
    periods = [{"date": (r.get("date") or "")[:10], "n_long": _num(r.get("n_long")), "turnover": _num(r.get("turnover"))}
               for r in _csv(folder / "periods.csv")]
    res = {}
    if (folder / "result.json").is_file():
        res = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    # the run store's record adds what SOPHIE's runner computed: standard metrics (CAGR, Sharpe, drawdown, PSR),
    # the in-sample / out-of-sample split, and every warning (the engine's checks, red flags)
    stored = _stored_run(home, run_id) or {}
    metrics = {**res.get("metrics", {}), **(stored.get("metrics") or {})}
    warnings = list(dict.fromkeys([*(stored.get("warnings") or []), *res.get("warnings", [])]))
    return {"run_id": run_id, "equity": eq, "long": long_, "short": short_, "bench": bench, "ic": ic,
            "quintiles": quint, "periods": periods, "metrics": metrics, "notes": stored.get("notes") or res.get("notes", []),
            "warnings": warnings, "params": ((stored.get("spec") or {}).get("params") or {})}


def _stored_run(home: Path, run_id: str) -> dict | None:
    from types import SimpleNamespace

    from sophie_code.quant.store import RunStore

    q = Path(home) / "quant"
    try:
        return RunStore(SimpleNamespace(root=q, runs_db=q / "runs.sqlite", runs_dir=q / "runs")).get(run_id)
    except Exception:  # noqa: BLE001 - the tab still shows the run's own files
        return None


def api(route: str, qs: dict, home, store) -> tuple[int, object]:
    from sophie_factor_research.strategy import LAYERS, OTHER_DATA, on_panel, strategy_dirs

    if home is None:
        return 404, {"error": "no SOPHIE home"}
    if route == "/api/factors":
        rows = []
        for sid, folder in strategy_dirs(home):
            d = json.loads((folder / "strategy.json").read_text(encoding="utf-8"))
            rows.append({"id": sid, "project": sid.split("/")[0], "name": d["name"], "status": d["status"],
                         "hypothesis": d["hypothesis"], "updated": d.get("updated", ""),
                         "verdict": (d.get("verdict") or {}).get("pass")})
        m = _manifest(home)
        return 200, {"strategies": rows, "layers": LAYERS,
                     "panel": {"summary": m.get("summary"), "built_at": m.get("built_at")} if m else None}
    if route == "/api/factors/13f":  # the last watchlist, written by form13f.sync
        f = Path(home) / "quant" / "form13f_watchlist.json"
        return 200, {"watchlist": json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None}
    if route == "/api/factors/13f-follow":  # the rolling test, written by form13f.follow
        f = Path(home) / "quant" / "form13f_follow.json"
        return 200, {"follow": json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None}
    if route == "/api/factors/one":
        sid = (qs.get("id") or [""])[0]
        if not ID_RE.match(sid):
            return 400, {"error": "bad strategy id"}
        folder = dict(strategy_dirs(home)).get(sid)
        if folder is None:
            return 404, {"error": "no such factor strategy"}
        d = json.loads((folder / "strategy.json").read_text(encoding="utf-8"))
        rec = folder / "STRATEGY.md"
        report = None
        if d.get("factor_report") and RUN_RE.match(d["factor_report"]):
            f = Path(home) / "quant" / "factor_reports" / d["factor_report"] / "report.json"
            if f.is_file():
                report = json.loads(f.read_text(encoding="utf-8"))
        explained = {}
        for kind, e in (d.get("explanations") or {}).items():
            f = Path(e.get("file") or "")
            if kind == "audio":
                explained[kind] = {"saved": e.get("saved"), "project_path": e.get("project_path")}
            elif f.is_file() and folder.resolve() in f.resolve().parents:  # only the strategy's own files
                explained[kind] = {"saved": e.get("saved"), "text": f.read_text(encoding="utf-8")}
        return 200, {"strategy": d, "record": rec.read_text(encoding="utf-8") if rec.is_file() else "",
                     "layers": LAYERS, "manifest": _manifest(home) if on_panel(_Rec(d)) else None,
                     "data_about": None if on_panel(_Rec(d)) else OTHER_DATA,
                     "data_desc": None if on_panel(_Rec(d)) else _dataset_about(home, (d.get("base") or {}).get("data")),
                     "report": report, "explained": explained,
                     "project": sid.split("/")[0]}
    if route == "/api/factors/run":
        rid = (qs.get("id") or [""])[0]
        if not RUN_RE.match(rid):
            return 400, {"error": "bad run id"}
        if not (Path(home) / "quant" / "runs" / rid).is_dir():
            return 404, {"error": "no such run"}
        return 200, run_detail(home, rid)
    return 404, {"error": "unknown factors route"}


BODY = r"""<div class="layout">
  <aside>
    <div class="label">Factor strategies</div>
    <div id="list" class="muted">Loading…</div>
    <div class="label">Holdings</div>
    <button class="item" id="b13f"><span class="t">13F watchlist</span><span class="m">what the firms you follow bought and sold</span></button>
    <button class="item" id="bfollow"><span class="t">13F: who keeps winning</span><span class="m">rolling test of copying the best records</span></button>
    <div class="label">Equity panel</div>
    <div id="panel" class="muted" style="font-size:12px"></div>
  </aside>
  <main id="detail"><div class="card muted">Loading…</div></main>
</div>
<style>
  .strip { display: flex; gap: 6px; flex-wrap: wrap; }
  .layer { flex: 1; min-width: 118px; text-align: left; cursor: pointer; border: 1px solid var(--border); background: var(--panel-2);
    border-radius: 10px; padding: 9px 11px; color: var(--text); font-family: inherit; transition: border-color 120ms, background 120ms; }
  .layer:hover { border-color: var(--border-strong); }
  .layer.active { border-color: var(--accent); background: var(--accent-soft); }
  .layer .n { font-size: 10.5px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); font-weight: 700; }
  .layer .v { font-size: 15px; font-weight: 700; margin-top: 3px; }
  .layer .s { font-size: 11px; color: var(--muted); margin-top: 1px; }
  .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 5px; vertical-align: 0; }
  .dot.ok { background: var(--green); } .dot.warn { background: var(--amber); } .dot.off { background: var(--border-strong); }
  .explain { font-size: 13.5px; line-height: 1.6; color: var(--text-soft); margin: 4px 0 12px; }
  svg text { fill: var(--muted); font-size: 11px; }
</style>
<script>
__COMMON_JS__
let DATA = null, ONE = null, RUN = null;
const pct = (v, d = 1) => v == null ? "-" : (v * 100).toFixed(d) + "%";
const num = (v, d = 3) => v == null ? "-" : Number(v).toFixed(d);
function lines(series, opts = {}) {  // series: [{name, color, points: [[date, value]]}]
  const W = 900, H = opts.h || 240, P = 38;
  const all = series.flatMap(s => s.points.filter(p => p[1] != null));
  if (!all.length) return `<div class="muted">No data.</div>`;
  const ts = all.map(p => Date.parse(p[0])), ys = all.map(p => p[1]);
  const t0 = Math.min(...ts), t1 = Math.max(...ts), lo = Math.min(...ys), hi = Math.max(...ys), sp = (hi - lo) || 1;
  const x = d => P + (Date.parse(d) - t0) / ((t1 - t0) || 1) * (W - 2 * P), y = v => H - P - (v - lo) / sp * (H - 2 * P);
  let cut = "";
  if (opts.cut && Date.parse(opts.cut) > t0 && Date.parse(opts.cut) < t1) {
    const cx = x(opts.cut).toFixed(1);
    cut = `<rect x="${cx}" y="${P / 2}" width="${(W - P - cx).toFixed(1)}" height="${H - 1.5 * P}" fill="var(--accent-soft)"/>` +
          `<text x="${+cx + 6}" y="${P / 2 + 12}">holdout →</text>`;
  }
  const paths = series.map(s => `<path d="${s.points.filter(p => p[1] != null).map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join("")}" fill="none" stroke="${s.color}" stroke-width="1.6"/>`).join("");
  const legend = series.map((s, i) => `<text x="${P + i * 150}" y="${H - 6}" style="fill:${s.color}">■ ${esc(s.name)}</text>`).join("");
  const fmtY = opts.fmt || (v => v.toFixed(2));
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">${cut}<text x="${P}" y="14">${fmtY(hi)}</text>` +
    `<text x="${P}" y="${H - P + 14}">${fmtY(lo)} · ${esc(new Date(t0).toISOString().slice(0, 10))}</text>` +
    `<text x="${W - P}" y="${H - P + 14}" text-anchor="end">${esc(new Date(t1).toISOString().slice(0, 10))}</text>${paths}${legend}</svg>`;
}
function bars(items, opts = {}) {  // items: [[label, value]]
  const W = 900, H = opts.h || 200, P = 34, vals = items.map(i => i[1] || 0);
  if (!items.length) return `<div class="muted">No data.</div>`;
  const hi = Math.max(0, ...vals), lo = Math.min(0, ...vals), sp = (hi - lo) || 1, bw = (W - 2 * P) / items.length;
  const y = v => P / 2 + (hi - v) / sp * (H - 1.5 * P), zero = y(0), f = opts.fmt || (v => pct(v, 2));
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto"><line x1="${P}" x2="${W - P}" y1="${zero}" y2="${zero}" stroke="var(--border-strong)"/>` +
    items.map(([lab, v], i) => { const top = Math.min(y(v || 0), zero), h = Math.abs(y(v || 0) - zero);
      return `<rect x="${(P + i * bw + bw * 0.15).toFixed(1)}" y="${top.toFixed(1)}" width="${(bw * 0.7).toFixed(1)}" height="${Math.max(h, 1).toFixed(1)}" fill="${(v || 0) >= 0 ? "var(--green)" : "var(--red)"}" rx="3"/>` +
        (items.length <= 30 ? `<text x="${(P + i * bw + bw / 2).toFixed(1)}" y="${H - 6}" text-anchor="middle">${esc(lab)}</text>` +
        `<text x="${(P + i * bw + bw / 2).toFixed(1)}" y="${(top - 4).toFixed(1)}" text-anchor="middle">${esc(f(v))}</text>` : ""); }).join("") + "</svg>";
}
function badge(st) {
  const col = st === "accepted" ? "var(--green)" : st === "rejected" ? "var(--red)" : "var(--accent)";
  return `<span style="font-size:11px;font-weight:700;color:${col}">${esc(st)}</span>`;
}
function drawList() {
  const el = document.getElementById("list");
  document.getElementById("panel").textContent = DATA.panel ? `${DATA.panel.summary} (built ${String(DATA.panel.built_at).slice(0, 16)})` : "Not built: ask SOPHIE to run equity_panel_sync.";
  if (!DATA.strategies.length) { el.innerHTML = `<div class="muted">No factor strategies yet. Ask SOPHIE: "set up a factor strategy for …" (factor_strategy create).</div>`; return; }
  el.innerHTML = DATA.strategies.map(s => `<button class="item" data-id="${esc(s.id)}"><span class="t">${esc(s.name)} ${badge(s.status)}</span>` +
    `<span class="m">${esc(s.project === "_" ? "no project" : s.project)} · ${esc(s.hypothesis.slice(0, 90))}</span></button>`).join("");
  el.querySelectorAll(".item").forEach(b => b.onclick = () => show(b.dataset.id));
}
function focusRun(st) {  // the holdout run when there is one, else the first in-sample variant
  const h = st.runs.holdout;
  if (h && h.run_id) return {id: h.run_id, label: `holdout · ${h.variant}`};
  const is = st.runs.in_sample || {}, k = Object.keys(is)[0];
  return k ? {id: is[k], label: `in-sample · ${k}`} : null;
}
function layerValue(key) {
  const st = ONE.strategy, m = (RUN && RUN.metrics) || {}, man = ONE.manifest, rep = ONE.report;
  const c = man ? man.counts || {} : {};
  switch (key) {
    case "data": if (ONE.data_about) return [(st.base || {}).data || "-", "own qlib folder", "ok"];
      return man ? [c.symbols_with_prices + " stocks", `${c.members_without_prices} delisted missing`, "warn"] : ["-", "panel not built", "off"];
    case "factors": {  // the charted run's own factors (the variant shown), else the base spec's
      const f = (RUN && RUN.params && RUN.params.factors) || (st.base.params || {}).factors || [];
      const ic = rep && rep.factors && rep.factors.composite ? rep.factors.composite.ic_mean : null;
      return [f.length + " factor" + (f.length === 1 ? "" : "s"), ic == null ? "no report yet" : "composite IC " + num(ic), ic == null ? "off" : Math.abs(ic) >= 0.02 ? "ok" : "warn"]; }
    case "model": return RUN ? ["IC " + num(m.ic_mean), (m.model || "composite") + " · t " + num(m.ic_t, 2), (m.ic_mean || 0) >= 0.02 ? "ok" : "warn"] : ["-", "not run", "off"];
    case "filter": return RUN && m.eligible_avg != null ? [Math.round(m.eligible_avg) + " eligible", "per rebalance, after filters", "ok"]
      : [(st.base.params || {}).market || "sp500", "point-in-time members", "ok"];
    case "portfolio": return RUN ? [Math.round(m.avg_names_per_side || 0) + " per side", "turnover " + num(m.avg_turnover, 2), "ok"] : ["-", "not run", "off"];
    case "backtest": { const oos = (st.runs.holdout || {}).out_of_sample;
      return oos ? ["OOS CAGR " + pct(oos.cagr), "Sharpe " + num(oos.sharpe, 2), st.status === "accepted" ? "ok" : "warn"]
        : RUN ? ["CAGR " + pct(m.cagr), "in-sample", "warn"] : ["-", "not run", "off"]; }
    case "paper": return ["not built", "plan step 7", "off"];
  }
}
function layerPanel(key) {
  const st = ONE.strategy, m = (RUN && RUN.metrics) || {}, text = Object.fromEntries(ONE.layers.map(l => [l[0], l[2]]));
  let body = "";
  if (key === "data") {
    const man = ONE.manifest;
    if (ONE.data_about) body = `<div class="muted">Dataset <code>${esc((st.base || {}).data)}</code>${ONE.data_desc ? ": " + esc(ONE.data_desc) : ""}</div>`;
    else if (!man) body = `<div class="muted">The equity panel has not been built.</div>`;
    else {
      const c = man.counts || {};
      const checks = Object.values(man.checks || {}).flat().filter(r => r.rows);
      body = `<div class="kpis">` + [["stocks with prices", c.symbols_with_prices], ["index members", c.members], ["delisted, no prices", c.members_without_prices], ["fundamental rows", c.fundamental_rows]].map(([l, v]) => `<div class="kpi"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join("") + `</div>` +
        `<div class="label" style="margin-top:14px">Cleaning</div><div class="table-wrap"><table><thead><tr><th>check</th><th>action</th><th>rows</th><th>what</th></tr></thead><tbody>` +
        checks.map(r => `<tr><td>${esc(r.name)}</td><td>${esc(r.action)}</td><td>${Number(r.rows).toLocaleString()}</td><td>${esc(r.about)}</td></tr>`).join("") + `</tbody></table></div>` +
        `<p class="muted">${esc(man.survivorship || "")}</p>`;
    }
  } else if (key === "factors") {
    const rep = ONE.report;
    body = rep ? `<div class="muted">Single-factor research on ${esc(rep.start)} to ${esc(rep.end)} (in-sample), ${rep.periods} periods.</div>` +
      `<div class="table-wrap" style="margin-top:8px"><table><thead><tr><th>factor</th><th>what it captures</th><th>rank IC</th><th>IC t</th><th>hit</th><th>Q5-Q1</th><th>autocorr</th></tr></thead><tbody>` +
      Object.entries(rep.factors).map(([n, r]) => `<tr><td>${esc(n)}</td><td style="white-space:normal">${esc(r.about)}</td><td class="num">${num(r.ic_mean)}</td><td class="num">${num(r.ic_t, 2)}</td><td class="num">${pct(r.ic_hit, 0)}</td><td class="num">${pct(r.q5_minus_q1, 2)}</td><td class="num">${num(r.rank_autocorr, 2)}</td></tr>`).join("") + `</tbody></table></div>` +
      `<div class="label" style="margin-top:14px">Rank IC of each factor, in-sample</div>` + bars(Object.entries(rep.factors).map(([n, r]) => [n, r.ic_mean]), {fmt: v => num(v)})
      : `<div class="muted">No factor report yet (factor_strategy in_sample runs one).</div>`;
  } else if (key === "model") {
    if (RUN) {
      const byYear = {}; RUN.ic.forEach(([d, v]) => { if (v != null) (byYear[d.slice(0, 4)] ||= []).push(v); });
      body = `<div class="kpis">` + [["mean rank IC", num(m.ic_mean)], ["IC t-stat", num(m.ic_t, 2)], ["IC > 0", pct(m.ic_hit, 0)], ["IC IR (annual)", num(m.ic_ir, 2)]].map(([l, v]) => `<div class="kpi"><b>${v}</b><span>${l}</span></div>`).join("") + `</div>` +
        `<div class="label" style="margin-top:14px">Composite rank IC by year (${esc(RUN.label)})</div>` + bars(Object.entries(byYear).map(([y, v]) => [y, v.reduce((a, b) => a + b, 0) / v.length]), {fmt: v => num(v, 2)}) +
        `<div class="label" style="margin-top:14px">Each factor's rank IC inside the model's universe</div>` + bars(Object.entries(m.factor_rank_ic || {}), {fmt: v => num(v)}) +
        (m.feature_importance ? `<div class="label" style="margin-top:14px">LightGBM feature importance (gain share, mean over ${(m.retrains || []).length} yearly retrains)</div>` + bars(Object.entries(m.feature_importance), {fmt: v => pct(v, 0)}) : "") +
        (m.factor_weights_mean ? `<div class="label" style="margin-top:14px">Mean IC weight of each factor (trailing, finished windows only)</div>` + bars(Object.entries(m.factor_weights_mean), {fmt: v => pct(v, 0)}) : "") +
        `<p class="muted">Model <code>${esc(m.model || "composite")}</code>${m.neutralize === "sector" ? " · ranks demeaned within sector" : ""}.</p>`;
    } else body = `<div class="muted">Not run yet.</div>`;
  } else if (key === "filter") {
    const q = (st.base.params || {}).quantile || 0.2;
    body = RUN ? (m.filter_excluded_avg ? `<div class="kpis">` + [["eligible per rebalance", Math.round(m.eligible_avg)]].map(([l, v]) => `<div class="kpi"><b>${v}</b><span>${l}</span></div>`).join("") + `</div>` +
        `<div class="label" style="margin-top:14px">Index members each filter excluded, on average per rebalance (each filter on its own)</div>` +
        bars(Object.entries(m.filter_excluded_avg), {fmt: v => Math.round(v)}) : "") +
      `<div class="label" style="margin-top:14px">Names held per side at each rebalance</div>` +
      lines([{name: "names per side", color: "var(--accent)", points: RUN.periods.map(p => [p.date, p.n_long])}], {fmt: v => v.toFixed(0), h: 200})
      : `<div class="muted">Not run yet.</div>`;
  } else if (key === "portfolio") {
    body = RUN ? `<div class="kpis">` + [["names per side", Math.round(m.avg_names_per_side || 0)], ["turnover / rebalance", num(m.avg_turnover, 2)], ["beta to SPY", num(m.beta, 2)], ["rebalances", m.rebalances]].map(([l, v]) => `<div class="kpi"><b>${v}</b><span>${l}</span></div>`).join("") + `</div>` +
      (m.exposures ? `<div class="label" style="margin-top:14px">What the book bets on: style exposure, long basket's mean rank minus the short basket's (-1..1; + = higher values: size below 0 = smaller stocks)</div>` +
        bars(Object.entries(m.exposures).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])), {fmt: v => (v >= 0 ? "+" : "") + v.toFixed(2)}) : "") +
      `<div class="label" style="margin-top:14px">Mean return per period by quintile of the score (Q5 = top, held long; Q1 = bottom, held short)</div>` + bars(Object.entries(RUN.quintiles)) +
      (m.optimizer ? `<div class="label" style="margin-top:14px">Optimizer: ${m.optimizer.solves} solves, ${m.optimizer.fallbacks} fallbacks; share of rebalances each limit was binding</div>` +
        bars(Object.entries(m.optimizer.binding_share || {}), {fmt: v => pct(v, 0)}) : "") +
      `<div class="label" style="margin-top:14px">Turnover at each rebalance (share of equity, both sides)</div>` +
      lines([{name: "turnover", color: "var(--violet)", points: RUN.periods.map(p => [p.date, p.turnover])}], {fmt: v => v.toFixed(2), h: 180})
      : `<div class="muted">Not run yet.</div>`;
  } else if (key === "backtest") {
    if (RUN) {
      const oos = (st.runs.holdout || {}).out_of_sample, v = st.verdict;
      const cut = st.runs.holdout ? st.holdout_start : null;
      body = `<div class="label">${esc(RUN.label)}: the book's equity after costs and borrow (growth of 1)</div>` +
        lines([{name: "long minus short (equity)", color: "var(--green)", points: RUN.equity.map(p => [p[0], p[1] / RUN.equity[0][1]])}], {cut, h: 240}) +
        `<div class="label" style="margin-top:14px">Each basket's own growth, and SPY: the book earns the long basket minus the short basket</div>` +
        lines([{name: "long basket", color: "var(--accent)", points: RUN.long}, {name: "short basket", color: "var(--red)", points: RUN.short},
               {name: "SPY", color: "var(--muted)", points: RUN.bench}], {cut, h: 240}) +
        `<div class="kpis">` + [["CAGR", pct(m.cagr)], ["Sharpe", num(m.sharpe, 2)], ["max drawdown", pct(m.max_drawdown)], ["cost drag / yr", pct(m.cost_drag_ann)], ["borrow / yr", pct(m.borrow_drag_ann)]].map(([l, x]) => `<div class="kpi"><b>${x}</b><span>${l} (whole run)</span></div>`).join("") + `</div>` +
        (oos ? `<div class="label" style="margin-top:14px">Holdout, out of sample from ${esc(st.holdout_start)}</div><div class="kpis">` + [["CAGR", pct(oos.cagr)], ["Sharpe", num(oos.sharpe, 2)], ["PSR", num(oos.psr, 2)], ["max drawdown", pct(oos.max_drawdown)]].map(([l, x]) => `<div class="kpi"><b>${x}</b><span>${l}</span></div>`).join("") + `</div>` : "") +
        (v ? `<div class="label" style="margin-top:14px">Kill criteria: ${v.pass ? "<span style='color:var(--green)'>ACCEPTED</span>" : "<span style='color:var(--red)'>REJECTED</span>"}</div><div class="table-wrap"><table><thead><tr><th>criterion</th><th>value</th><th>target</th><th>pass</th></tr></thead><tbody>` +
          v.criteria.map(c => `<tr><td>${esc(c.criterion)}</td><td class="num">${num(c.value)}</td><td class="num">${num(c.target)}</td><td>${c.pass ? "yes" : "no"}</td></tr>`).join("") + `</tbody></table></div>` : "") +
        (st.selection && st.selection.dsr_in_sample != null ? `<div class="label" style="margin-top:14px">Selection</div><p>` +
          `<code>${esc(st.selection.variant)}</code> was the best of ${st.selection.n_trials} trial(s) in-sample; Deflated Sharpe ` +
          `<strong>${num(st.selection.dsr_in_sample, 2)}</strong> ${st.selection.dsr_in_sample < 0.95 ? "(under 0.95: within the luck of picking the best)" : "(above 0.95)"}.</p>` : "") +
        (m.gate ? `<div class="label" style="margin-top:14px">Pass gate: ${m.gate.pass ? "<span style='color:var(--green)'>passed</span>" : "<span style='color:var(--red)'>not passed</span>"} (a reading aid; the kill criteria decide)</div><div class="table-wrap"><table><thead><tr><th>check</th><th>value</th><th>pass</th><th>asks</th></tr></thead><tbody>` +
          m.gate.checks.map(c => `<tr><td>${esc(c.check)}</td><td class="num">${num(c.value)}</td><td>${c.pass ? "yes" : "no"}</td><td style="white-space:normal">${esc(c.about)}</td></tr>`).join("") + `</tbody></table></div>` : "") +
        ((RUN.warnings || []).length ? `<div class="label" style="margin-top:14px">Warnings</div>` + RUN.warnings.map(w => `<div class="err">• ${esc(w)}</div>`).join("") : "");
    } else body = `<div class="muted">Not run yet.</div>`;
  } else body = `<div class="muted">Paper trading is not built yet (plan step 7).</div>`;
  return `<div class="card"><div class="label">${esc(ONE.layers.find(l => l[0] === key)[1])}</div><div class="explain">${esc(key === "data" && ONE.data_about ? ONE.data_about : text[key])}</div>${body}</div>`;
}
function nlmPanel() {  // NotebookLM's explanations of this strategy (explain.py), filed by factor_strategy save_explanation
  const ex = ONE.explained || {}, st = ONE.strategy;
  const audio = ex.audio && ex.audio.project_path
    ? `<audio controls preload="none" style="width:100%" src="/projects/file?slug=${encodeURIComponent(ONE.project)}&path=${encodeURIComponent(ex.audio.project_path)}"></audio>`
    : `<div class="muted">No audio overview yet.</div>`;
  const text = (k, title) => ex[k] ? `<div class="label" style="margin-top:14px">${title} <span class="muted" style="text-transform:none;letter-spacing:0">saved ${esc(String(ex[k].saved).slice(0, 16))}</span></div><div style="font-size:13.5px;line-height:1.6">${mdRender(ex[k].text)}</div>`
                                   : `<div class="label" style="margin-top:14px">${title}</div><div class="muted">Not saved yet.</div>`;
  return `<div class="card"><div class="label">NotebookLM explanations</div>` +
    `<div class="explain">NotebookLM read this strategy's record (EXPLAIN.md: the record plus a primer on reading it) and answered three fixed questions. Ask SOPHIE: "explain ${esc(st.name)} with NotebookLM".</div>` +
    `<div class="label">Audio overview</div>${audio}` + text("briefing", "Briefing for a portfolio manager") + text("critique", "A risk manager's critique") + `</div>`;
}
function draw(active) {
  const st = ONE.strategy;
  const strip = ONE.layers.map(([k, title]) => { const [v, s, cls] = layerValue(k);
    return `<button class="layer ${k === active ? "active" : ""}" data-k="${k}"><div class="n"><span class="dot ${cls}"></span>${esc(title)}</div><div class="v">${esc(v)}</div><div class="s">${esc(s)}</div></button>`; }).join("");
  const fr = focusRun(st);
  document.getElementById("detail").innerHTML =
    `<div class="card"><div class="head"><strong style="font-size:16px">${esc(st.name)}</strong> ${badge(st.status)}` +
    `<span class="end"><button class="btn sm" id="nlmBtn">NotebookLM${Object.keys(ONE.explained || {}).length ? " (" + Object.keys(ONE.explained).length + ")" : ""}</button><button class="btn sm" id="recBtn">Record (STRATEGY.md)</button></span></div>` +
    `<div class="muted" style="margin-top:4px">${esc(st.hypothesis)}</div>` +
    `<div class="muted" style="margin-top:4px">data ${esc(st.base.data)} ${esc(st.base.start)} to ${esc(st.base.end)} · holdout from ${esc(st.holdout_start)}${fr ? ` · charts from run <a class="link" href="/runs?id=${esc(fr.id)}"><code>${esc(fr.id)}</code></a> (${esc(fr.label)})` : ""}</div>` +
    `<div class="strip" style="margin-top:12px">${strip}</div></div>` +
    (active === "record" ? `<div class="card" style="font-size:13.5px;line-height:1.6">${ONE.record ? mdRender(ONE.record) : '<span class="muted">No record yet.</span>'}</div>`
      : active === "notebooklm" ? nlmPanel() : layerPanel(active));
  document.querySelectorAll(".layer").forEach(b => b.onclick = () => draw(b.dataset.k));
  document.getElementById("recBtn").onclick = () => draw("record");
  document.getElementById("nlmBtn").onclick = () => draw("notebooklm");
}
const ACT = {new: "var(--green)", added: "var(--green)", cut: "var(--red)", sold: "var(--red)", held: "var(--muted)"};
const act = a => `<span style="color:${ACT[a] || "inherit"};font-weight:600">${esc(a)}</span>`;
const move = v => v == null ? "-" : (v > 0 ? "+" : "") + pct(v, 0);
let W13 = null;
function mark(id) {  // the one active entry of the side list ("" = none of the fixed ones)
  document.querySelectorAll("aside .item").forEach(b => b.classList.toggle("active", b.id !== "" && b.id === id));
}
async function show13f(firm) {
  mark("b13f");
  history.replaceState(null, "", "/factors?view=13f" + (firm ? "&firm=" + encodeURIComponent(firm) : ""));
  if (!W13) W13 = (await fetch("/api/factors/13f").then(r => r.json())).watchlist;
  const el = document.getElementById("detail"), w = W13;
  if (!w) { el.innerHTML = `<div class="card muted">No watchlist yet. Ask SOPHIE to run holdings_13f_sync.</div>`; return; }
  const r = w.firms.find(x => x.name === firm);
  el.innerHTML = r ? firm13f(r, w) : overview13f(w);
  el.querySelectorAll("[data-firm]").forEach(b => b.onclick = () => show13f(b.dataset.firm));
}
function overview13f(w) {
  const names = (r, a) => esc(r.positions.filter(m => m.action === a).map(m => m.ticker || m.name).slice(0, 12).join(", ")) || "-";
  const link = n => `<button class="btn sm" data-firm="${esc(n)}">${esc(n)}</button>`;
  const rows = w.firms.map(r => r.status !== "ok"
    ? `<tr><td style="white-space:normal">${link(r.name)}<div class="muted" style="font-size:11.5px;margin-top:3px">${esc(r.group)}</div></td><td colspan="6" style="white-space:normal">${esc(r.status)}: ${esc(r.message)}</td></tr>`
    : `<tr><td style="white-space:normal">${link(r.name)}<div class="muted" style="font-size:11.5px;margin-top:3px">${esc(r.group)}</div></td><td class="num">${num(r.value / 1e9, 2)}</td><td class="num">${r.names}</td><td class="num">${pct(r.top10, 0)}</td>` +
      `<td class="num">${pct(r.kept_1y, 0)}</td><td style="white-space:normal">${names(r, "new")}</td><td style="white-space:normal">${names(r, "sold")}</td></tr>`).join("");
  const both = w.shared.map(s => `<tr><td>${esc(s.ticker || "-")}</td><td>${esc(s.name)}</td><td style="white-space:normal">${s.firms.map(f => `${esc(f.firm)} ${pct(f.weight)} ${act(f.action)}`).join("<br>")}</td><td class="num">${move(s.since)}</td></tr>`).join("");
  return `<div class="card"><strong style="font-size:16px">13F watchlist: holdings of ${esc(w.period)}</strong>` +
    `<div class="muted" style="margin-top:4px">Filing deadline ${esc(w.deadline)} · next ${esc(w.next_deadline)} · built ${esc(w.built.slice(0, 16))} · frozen: ${esc((w.logs || []).join(", ") || "none")}</div>` +
    `<div class="explain">A reading list, not a signal. "Kept" is the share of last year's book in names still held: high means the filing delay matters less.</div>` +
    `<div class="table-wrap"><table><thead><tr><th>firm</th><th>$bn</th><th>stocks</th><th>top 10</th><th>kept 1y</th><th>new</th><th>sold</th></tr></thead><tbody>${rows}</tbody></table></div></div>` +
    `<div class="card"><div class="label">Among the main positions of several firms</div>` + (both ? `<div class="table-wrap"><table><thead><tr><th>ticker</th><th>name</th><th>held by (weight, action)</th><th>since quarter end</th></tr></thead><tbody>${both}</tbody></table></div>` : `<div class="muted">None this quarter.</div>`) + `</div>` + limits13f(w);
}
function limits13f(w) { return `<div class="card muted" style="font-size:12.5px">${w.limits.map(esc).join("<br>")}</div>`; }
function firm13f(r, w) {
  const back = `<button class="btn sm" data-firm="">All firms</button>`;
  if (r.status !== "ok") return `<div class="card"><div class="head"><strong style="font-size:16px">${esc(r.name)}</strong><span class="end">${back}</span></div><div class="muted">${esc(r.message)}</div></div>`;
  const rows = r.positions.map(m => `<tr><td>${esc(m.ticker || "-")}</td><td style="white-space:normal">${esc(m.name)}${m.ticker ? "" : ` <span class="muted">(${esc(m.cls)}; no US listing)</span>`}</td><td>${act(m.action)}${m.split ? " (split)" : ""}</td><td class="num">${move(m.change)}</td>` +
    `<td class="num">${pct(m.weight)}</td><td class="num">${pct(m.weight_before)}</td><td class="num">${num(m.value / 1e6, 1)}</td><td class="num">${move(m.since)}</td></tr>`).join("");
  const opts = r.options.length ? `<div class="label" style="margin-top:14px">Options, not in the weights</div><div class="muted">${r.options.map(o => `${esc(o.kind)} ${esc(o.ticker || o.name)} $${num(o.value / 1e6, 0)}m`).join(" · ")}</div>` : "";
  return `<div class="card"><div class="head"><strong style="font-size:16px">${esc(r.name)}</strong><span class="end">${back}</span></div>` +
    `<div class="muted" style="margin-top:4px">${esc(r.group)}${r.note ? " · " + esc(r.note) : ""} · filed ${esc(r.filed)}${r.amended ? " (amended)" : ""} · $${num(r.value / 1e9, 2)}bn in ${r.names} stocks · kept ${pct(r.kept_1q, 0)} / ${pct(r.kept_1y, 0)} / ${pct(r.kept_2y, 0)} after 1 quarter / 1 year / 2 years</div>` +
    `<div class="table-wrap" style="margin-top:10px"><table><thead><tr><th>ticker</th><th>name</th><th>action</th><th>shares</th><th>weight</th><th>before</th><th>$m</th><th>since quarter end</th></tr></thead><tbody>${rows}</tbody></table></div>${opts}</div>` + limits13f(w);
}
const table = (head, rows) => `<div class="table-wrap"><table><thead><tr>${head.map((h, i) => `<th${i ? ` style="text-align:right"` : ""}>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr>${r.join("")}</tr>`).join("")}</tbody></table></div>`;
const td = v => `<td class="num">${v}</td>`, yrs = q => `${q / 4}y`, sgn = v => `<span style="color:${v > 0 ? "var(--green)" : "var(--red)"}">${v > 0 ? "+" : ""}${num(v, 2)}</span>`;
async function showFollow() {
  mark("bfollow");
  history.replaceState(null, "", "/factors?view=13f-follow");
  const el = document.getElementById("detail"), r = (await fetch("/api/factors/13f-follow").then(x => x.json())).follow;
  if (!r) { el.innerHTML = `<div class="card muted">No result yet. Ask SOPHIE to run holdings_13f_follow with rerun=True.</div>`; return; }
  const s = r.rolling, w = r.persistence, p = r.portfolio, now = r.used[r.used.length - 1], c = r.config;
  const one = w.share[0], last = w.share[w.share.length - 1], next = w.fade[0];
  const row = (n, x) => [`<td>${n}</td>`, td(num(x.sharpe, 2)), td(pct(x.ret)), td(pct(x.worst_fall, 0))];
  const grid = c.horizons.flatMap(h => c.rules.map(k => [h, k])).filter(([h, k]) => r.cells.some(x => x.horizon === h && x.rule === k)).map(([h, k]) =>
    [`<td>${yrs(h)}, ${k === "lead" ? "size of the lead" : "years won"}</td>`, ...c.tops.map(t => { const x = r.cells.find(y => y.top === t && y.horizon === h && y.rule === k); return td(`${num(x.sharpe, 2)}<br>${sgn(x.sharpe - x.market_sharpe)}`); })]);
  const after = c.horizons.map(h => [`<td>${yrs(h)}</td>`, ...c.tops.map(t => { const x = w.after.find(y => y.top === t && y.horizon === h); return td(x ? pct(x.win, 0) : "-"); }), td(pct((w.after.find(y => y.horizon === h) || {}).everyone, 0))]);
  el.innerHTML = `<div class="card"><strong style="font-size:16px">13F: who keeps winning?</strong> ${badge(r.passed ? "accepted" : "rejected")}` +
    `<div class="muted" style="margin-top:4px">win rates from ${esc(w.from)}, rolling test from ${esc(s.from)}, both to ${esc(s.to)} · about ${Math.round(w.filers)} filers a year · built ${esc(r.built.slice(0, 16))}</div>` +
    `<div class="explain">A filer "wins" when copying its 10 largest stocks, after the filing deadline and after costs, had a higher Sharpe than the S&amp;P 500 (SPY). This is the copied book, not the manager's own return.</div>` +
    `<div class="explain"><strong>How many win?</strong> ${pct(one.win, 0)} in a year, ${pct(last.win, 0)} over ${last.quarters / 4} years. <strong>Do they keep winning?</strong> ${pct(next.winners, 0)} of a year's winners win the next year; ${pct(next.losers, 0)} of its losers do. ` +
    `<strong>Can you follow them?</strong> Copying the best records gave a Sharpe of ${num(s.sharpe, 2)} against ${num(s.market_sharpe, 2)} for SPY: the test ${r.passed ? "passed" : "failed"}.</div></div>` +
    `<div class="card"><div class="label">How many win, by length of the stretch</div>` + table(["stretch", "win", "lowest", "highest"], w.share.map(x => [`<td>${yrs(x.quarters)}</td>`, td(pct(x.win, 0)), td(pct(x.low, 0)), td(pct(x.high, 0))])) + `</div>` +
    `<div class="card"><div class="label">Winning years in a row, beside luck alone</div>` + table(["years in a row", "real", "luck alone"], w.streaks.map(x => [`<td>${x.years}</td>`, td(pct(x.real)), td(pct(x.luck))])) + `</div>` +
    `<div class="card"><div class="label">Share that win the next year, after the best past records</div>` + table(["record", ...c.tops.map(t => `best ${pct(t, 0)}`), "every filer"], after) + `</div>` +
    `<div class="card"><div class="label">The rolling strategy, after costs</div><div class="explain">Each quarter it uses the setting that had done best until then. Pass: a higher Sharpe than SPY overall and in both halves (lead ${sgn(s.half1)} and ${sgn(s.half2)}).` +
    `${r.beats_random == null ? "" : ` It beat ${pct(r.beats_random)} of random choices of as many filers.`}</div>` +
    lines([{name: "rolling strategy", color: "var(--accent)", points: r.equity.rolling}, {name: "SPY", color: "var(--muted)", points: r.equity.market}, {name: "copy every filer", color: "var(--amber)", points: r.equity.everyone}]) +
    table(["", "Sharpe", "return a year", "worst fall"], [row("rolling strategy", s), row("copy every filer", r.everyone), [`<td>SPY</td>`, td(num(s.market_sharpe, 2)), td(pct(s.market_ret)), td("-")]]) + `</div>` +
    `<div class="card"><div class="label">Every setting: Sharpe, and its lead over SPY</div>` + table(["record, ranked by", ...c.tops.map(t => `best ${pct(t, 0)}`)], grid) + `<div class="muted" style="margin-top:6px">${r.cells_ahead} of ${r.cells.length} settings beat SPY.</div></div>` +
    `<div class="card"><div class="label">What it would hold now</div>${r.passed ? "" : `<div class="explain">The strategy failed its test: this is not a recommendation.</div>`}` +
    `<div class="muted">Holdings of ${esc(p.period)}, held from ${esc(p.since)} · best ${pct(now.top, 0)} on ${now.horizon / 4} year(s) · ${p.funds.length} filers, ${p.stocks.length} stocks</div>` +
    table(["stock", "weight", "filers holding it"], p.stocks.slice(0, 20).map(x => [`<td>${esc(x.ticker || x.cusip)}</td>`, td(pct(x.weight)), td(x.funds)])) +
    `<div class="label" style="margin-top:14px">Filers, best record first</div><div class="muted" style="font-size:12.5px">${p.funds.slice(0, 40).map(f => esc(f.name)).join(" · ")}${p.funds.length > 40 ? ` · and ${p.funds.length - 40} more` : ""}</div></div>`;
}
async function show(id, layer) {
  mark("");
  document.querySelectorAll("#list .item").forEach(b => b.classList.toggle("active", b.dataset.id === id));
  history.replaceState(null, "", "/factors?id=" + encodeURIComponent(id));
  ONE = await fetch(`/api/factors/one?id=${encodeURIComponent(id)}`).then(x => x.json());
  if (ONE.error) { document.getElementById("detail").innerHTML = `<div class="card err">${esc(ONE.error)}</div>`; return; }
  const fr = focusRun(ONE.strategy);
  RUN = fr ? await fetch(`/api/factors/run?id=${encodeURIComponent(fr.id)}`).then(x => x.json()) : null;
  if (RUN && RUN.error) RUN = null;
  if (RUN) RUN.label = fr.label;
  draw(layer && (layer === "record" || layer === "notebooklm" || ONE.layers.some(l => l[0] === layer)) ? layer : ONE.strategy.runs.holdout ? "backtest" : "factors");
}
async function init() {
  DATA = await fetch("/api/factors").then(r => r.json());
  if (DATA.error) { document.getElementById("detail").innerHTML = `<div class="card err">${esc(DATA.error)}</div>`; return; }
  drawList();
  const q = new URLSearchParams(location.search), want = q.get("id");
  document.getElementById("b13f").onclick = () => show13f("");
  document.getElementById("bfollow").onclick = showFollow;
  if (q.get("view") === "13f") show13f(q.get("firm") || "");
  else if (q.get("view") === "13f-follow") showFollow();
  else if (want) show(want, q.get("layer"));  // ?layer= links straight to one layer, or "record"
  else if (DATA.strategies.length) show(DATA.strategies[0].id);
  else document.getElementById("detail").innerHTML = `<div class="card"><div class="label">How a factor strategy reads here</div>` +
    DATA.layers.map(l => `<p><strong>${esc(l[1])}.</strong> ${esc(l[2])}</p>`).join("") + `</div>`;
}
init();
</script>
"""


def tab():
    from sophie_code.extensions.viewer import ViewerTab

    return ViewerTab(name="Factors", path="/factors", body=lambda: BODY, api_prefix="/api/factors", api=api,
                     shared_header=True)
