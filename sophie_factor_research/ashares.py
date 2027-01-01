"""The viewer's A shares tab (`sophie_code.viewer_tabs` entry point): the China factor library and one stock at a time.

- **Factors:** the factor set of the China factor zoo (version 1: 26 factors in 7 families), each with its formula, source,
  data and when it is known (`catalogue.json`, written by sophie-pipeline's `china-factors` job beside its values), the
  zoo's result for it (`zoo_table.json` of the quant wiki's China strategies), and the build's coverage; then the Tushare
  data beside it (what is on disk, what only on demand) and Tushare's chart indicators as one grouped list.
- **Stock:** any A share by code or name: who it is (Shenwan sector, listing, CSI 300 / 500 membership, ST names), its price,
  its factor values and ranks by month with the family scores and the mix, its cost distribution (cyq_perf) and its
  reports as first published.

Read-only, files only (never the pipeline's code): SOPHIE_QUANT_DATA (cn_tushare, cn_factors, cn_zoo, qlib) and, for the
zoo's results, CN_ZOO_TABLE (default: the quant wiki beside sophie-code). Big files are read once per change (by mtime)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

CODE_RE = re.compile(r"^\d{6}\.(SH|SZ|BJ)$")
# Tushare's chart indicators (stk_factor_pro, 74 of them): computable from daily x adj_factor, so not downloaded.
INDICATORS = {
    "trend and moving averages": "ma 5/10/20/30/60/90/250, ema 5...250, expma 12/50, bbi, dmi adx/adxr/pdi/mdi, dfma dif, trix, trma, dpo, madpo",
    "momentum": "macd, macd dif/dea, roc, maroc, mtm, mtmma, kdj k/d/j, rsi 6/12/24, cci, wr, wr1, psy, psyma, vr, bias 1/2/3, brar ar/br, cr",
    "volatility and range": "atr, boll upper/mid/lower, mass, ma mass, ktn up/mid/down, taq up/mid/down",
    "volume": "obv, mfi, emv, maemv, asi, asit, xsii td1...td4",
}
SOURCES = [  # what the viewer says of each Tushare folder beside the factors
    ("daily", "prices (unadjusted) and money traded", "the price factors"),
    ("adj_factor", "the adjustment factor", "the price factors"),
    ("daily_basic", "valuations, turnover, market value", "value, trading and size factors"),
    ("income_vip", "income statements as first published (quarter files)", "report factors"),
    ("cyq_perf", "cost distribution: cost 5%-95%, weight_avg, winner_rate (per cent 0-100). An estimate from prices and turnover, not holder records; from 2018", "ideas 64, 86"),
    ("stk_nineturn", "TD nine-count flags (text: \"+9\" / \"-9\"); on demand", "idea 87"),
    ("stk_factor_pro", "74 chart indicators, back-adjusted; on demand (computable from daily x adj_factor)", "idea 85"),
]
_CACHE: dict = {}


def data_dir(home) -> Path:
    d = os.environ.get("SOPHIE_QUANT_DATA")
    return Path(d).expanduser() if d else Path(home) / "quant" / "data"


def zoo_table_path() -> Path | None:
    """CN_ZOO_TABLE, else the quant wiki beside this plugin's checkout or beside sophie-code's."""
    if p := os.environ.get("CN_ZOO_TABLE"):
        return Path(p)
    roots = [Path(__file__).resolve().parents[2]]
    try:
        import sophie_code

        roots.append(Path(sophie_code.__file__).resolve().parents[2])
    except Exception:  # noqa: BLE001
        pass
    for root in roots:
        f = root / "quant-wiki" / "strategies" / "china" / "zoo_table.json"
        if f.is_file():
            return f
    return None


def _cached(key: str, path: Path, load):
    """load(path), again only when the file changes."""
    if not path.exists():
        return None
    stamp = path.stat().st_mtime
    hit = _CACHE.get(key)
    if hit and hit[0] == (str(path), stamp):
        return hit[1]
    value = load(path)
    _CACHE[key] = ((str(path), stamp), value)
    return value


def _json(path: Path | None):
    return json.loads(path.read_text(encoding="utf-8")) if path and path.is_file() else None


def _folder(path: Path) -> dict:
    files = sorted(p.stem for p in path.glob("*.parquet")) if path.is_dir() else []
    return {"files": len(files), "first": files[0] if files else "", "last": files[-1] if files else ""}


# ---- the factor library ------------------------------------------------------------------------------------------------

def library(home) -> dict:
    d = data_dir(home)
    cat = _json(d / "cn_factors" / "zoo_v1_ts" / "catalogue.json")
    meta = _json(d / "cn_factors" / "zoo_v1_ts" / "meta.json")
    zoo = _json(zoo_table_path()) or {}
    cover = (meta or {}).get("coverage_of_safe_members", {})
    factors = []
    for f in (cat or {}).get("factors", []):
        z = zoo.get(f["name"]) or {}
        factors.append({**f, "coverage": cover.get(f["name"]),
                        "zoo": {k: z.get(k) for k in ("lead", "t", "lead17", "t17", "worst", "worst_t", "passes", "filter")} if z else None})
    families = [{"name": k, "zoo": {x: (zoo.get(k) or {}).get(x) for x in ("lead", "t", "lead17", "t17")}} for k in ((cat or {}).get("families") or {})]
    mix = zoo.get("All") and {x: zoo["All"].get(x) for x in ("lead", "t", "lead17", "t17", "worst", "worst_t")}
    ts = d / "cn_tushare"
    sources = [{"folder": f, "holds": holds, "for": use, **_folder(ts / f)} for f, holds, use in SOURCES]
    return {"catalogue": cat, "meta": meta, "factors": factors, "families": families, "mix": mix, "zoo_found": bool(zoo),
            "sources": sources, "indicators": INDICATORS, "built": bool(meta)}


# ---- one stock ---------------------------------------------------------------------------------------------------------

def _basics(d: Path) -> dict:
    """stock_basic, sw_members, index_weight and namechange, read once each."""
    import pandas as pd

    ts = d / "cn_tushare"
    out = {}
    for k, f in (("basic", "stock_basic"), ("sw", "sw_members"), ("weight", "index_weight"), ("names", "namechange")):
        out[k] = _cached(f, ts / f"{f}.parquet", pd.read_parquet)
    return out


def search(home, q: str, limit: int = 20) -> list[dict]:
    b = _basics(data_dir(home))["basic"]
    if b is None or not q.strip():
        return []
    q = q.strip().upper()
    hit = b[b.ts_code.str.upper().str.startswith(q) | b.symbol.astype(str).str.startswith(q) | b.name.astype(str).str.contains(q, regex=False)]
    return [{"code": r.ts_code, "name": r.name, "industry": getattr(r, "industry", ""), "status": getattr(r, "list_status", "")}
            for r in hit.head(limit).itertuples(index=False)]


def _values(d: Path):
    """The monthly factor table: the Tushare build (cn_factors) when there is one, else the zoo's own (cn_zoo, baostock
    and qlib), as (frame with month_end, ts_code and the columns, which)."""
    import pandas as pd

    ts_build = d / "cn_factors" / "zoo_v1_ts" / "values.parquet"
    if ts_build.exists():
        return _cached("values_ts", ts_build, pd.read_parquet), "the Tushare build (zoo-v1-ts)"
    zoo = d / "cn_zoo" / "final" / "zoo_values.parquet"

    def load(p):
        v = pd.read_parquet(p).reset_index()
        v.columns = ["month_end", "code", *v.columns[2:]]
        v["ts_code"] = v.code.str[2:] + "." + v.code.str[:2]
        return v.drop(columns="code")
    got = _cached("values_zoo", zoo, load)
    return got, ("the zoo's own values (baostock and qlib; the Tushare build is not there yet)" if got is not None else "")


def _ranks(values, families: list[str], factors: list[str]):
    """Each factor's and family's percentile rank among the month's stocks that have it (high is bought)."""
    key = ("ranks", id(values))
    if key not in _CACHE:
        cols = [c for c in [*factors, *families, "All"] if c in values.columns]
        r = values.groupby("month_end")[cols].rank(pct=True)
        r["month_end"], r["ts_code"] = values.month_end, values.ts_code
        _CACHE[key] = r
    return _CACHE[key]


def _qlib_close(d: Path, code: str):
    """Back-adjusted daily closes of one stock from the qlib bins (cn_paper's fresh copy first, then the research copy)."""
    import numpy as np
    import pandas as pd

    sym = code[-2:].lower() + code[:6]
    for root in (d / "cn_paper" / "qlib", d / "qlib" / "cn_qlib"):
        f = root / "features" / sym / "close.day.bin"
        cal = root / "calendars" / "day.txt"
        if f.is_file() and cal.is_file():
            days = pd.to_datetime(pd.read_csv(cal, header=None)[0])
            x = np.fromfile(f, dtype="<f4")
            i = int(x[0])
            return pd.Series(x[1:], index=days[i:i + len(x) - 1]).dropna()
    return None


def _day_rows(folder: Path, code: str, columns: list[str], last: int = 0):
    """One stock's rows from a folder of day files (the newest `last` files only when given)."""
    import pandas as pd
    import pyarrow.dataset as ds

    files = sorted(folder.glob("*.parquet"))[-last:] if last else sorted(folder.glob("*.parquet"))
    if not files:
        return None
    t = ds.dataset([str(f) for f in files], format="parquet").to_table(columns=["ts_code", "trade_date", *columns], filter=ds.field("ts_code") == code)
    return t.to_pandas().sort_values("trade_date") if t.num_rows else pd.DataFrame(columns=["ts_code", "trade_date", *columns])


def stock(home, code: str) -> dict:
    import pandas as pd

    d = data_dir(home)
    b = _basics(d)
    basic = b["basic"]
    row = basic[basic.ts_code == code] if basic is not None else None
    who = row.iloc[0].to_dict() if row is not None and len(row) else {"ts_code": code}
    sw = b["sw"]
    sectors = sw[sw.ts_code == code][["l1_name", "l2_name", "l3_name", "in_date", "out_date"]].to_dict("records") if sw is not None else []
    w = b["weight"]
    member = []
    if w is not None:
        m = w[w.con_code == code]
        for idx, g in m.groupby("index_code"):
            dates = sorted(g.trade_date.astype(str))
            member.append({"index": {"000300.SH": "CSI 300", "000905.SH": "CSI 500"}.get(idx, idx), "first": dates[0], "last": dates[-1], "lists": len(dates)})
    n = b["names"]
    names = n[n.ts_code == code].sort_values("start_date")[["name", "start_date", "end_date", "change_reason"]].to_dict("records") if n is not None else []
    # factors
    cat = _json(d / "cn_factors" / "zoo_v1_ts" / "catalogue.json") or {}
    fams = cat.get("families") or {}
    factors = [f for v in fams.values() for f in v]
    fam_cols = [c for c in ("family_value", "family_quality", "family_improvement", "family_past_price", "family_low_risk", "family_trading",
                            "Value", "Quality", "Improvement", "Past price", "Low risk", "Trading")]
    values, which = _values(d)
    monthly, latest = [], []
    if values is not None:
        fam_here = [c for c in fam_cols if c in values.columns]
        ranks = _ranks(values, fam_here, factors)
        mine, mine_r = values[values.ts_code == code], ranks[ranks.ts_code == code]
        if len(mine):
            for (_, v), (_, rk) in zip(mine.iterrows(), mine_r.iterrows()):
                monthly.append({"month_end": str(v.month_end)[:10], "All": _f(rk.get("All")),
                                **{c: _f(rk.get(c)) for c in fam_here}, **({"safe": bool(v.safe)} if "safe" in v else {})})
            v, rk = mine.iloc[-1], mine_r.iloc[-1]
            fam_of = {f: k for k, vv in fams.items() for f in vv}
            latest = [{"name": f, "family": fam_of.get(f, ""), "value": _f(v.get(f)), "rank": _f(rk.get(f))} for f in factors if f in mine.columns]
    close = _qlib_close(d, code)
    price = [{"date": str(k)[:10], "close": round(float(x), 4)} for k, x in close.iloc[-1250:].items()] if close is not None else []
    cyq = _day_rows(d / "cn_tushare" / "cyq_perf", code, ["winner_rate", "weight_avg", "cost_5pct", "cost_50pct", "cost_95pct"], last=260)
    iso = lambda t: f"{t[:4]}-{t[4:6]}-{t[6:8]}" if len(str(t)) == 8 else str(t)   # noqa: E731 - Tushare's YYYYMMDD, as the charts want
    cyq_rows = [] if cyq is None else [{"date": iso(r.trade_date), "winner_rate": _f(min(r.winner_rate, 100.0) if r.winner_rate == r.winner_rate else None),
                                        "weight_avg": _f(r.weight_avg), "cost_5pct": _f(r.cost_5pct), "cost_95pct": _f(r.cost_95pct)} for r in cyq.itertuples()]
    reports = []
    inc = d / "cn_tushare" / "income_vip"
    if inc.is_dir():
        files = sorted(inc.glob("*.parquet"))[-10:]
        parts = [pd.read_parquet(f, columns=[c for c in ("ts_code", "end_date", "f_ann_date", "ann_date", "report_type", "update_flag", "total_revenue", "n_income_attr_p")
                                             if c]) for f in files]
        r = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
        if len(r):
            r = r[(r.ts_code == code) & (r.report_type.astype(str) == "1")].sort_values(["end_date", "f_ann_date"]).drop_duplicates("end_date")
            reports = [{"quarter": x.end_date, "published": x.f_ann_date, "revenue": _f(x.total_revenue), "profit": _f(x.n_income_attr_p)} for x in r.itertuples()][::-1]
    return {"code": code, "who": {k: ("" if v is None or (isinstance(v, float) and v != v) else str(v)) for k, v in who.items()},
            "sectors": _clean(sectors), "member": member, "names": _clean(names),
            "values_from": which, "monthly": monthly, "latest": latest, "price": price, "cyq": cyq_rows, "reports": reports}


def _clean(rows: list[dict]) -> list[dict]:
    """Records with NaN (an open date, a missing name) as None: a browser refuses NaN in JSON."""
    return [{k: (None if isinstance(v, float) and v != v else v) for k, v in row.items()} for row in rows]


def _f(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if x != x else round(x, 6)


def api(route: str, qs: dict, home, store) -> tuple[int, object]:
    if home is None:
        return 404, {"error": "no SOPHIE home"}
    one = lambda k: (qs.get(k) or [""])[0]   # noqa: E731
    try:
        if route == "/api/ashares/library":
            return 200, library(home)
        if route == "/api/ashares/search":
            return 200, {"found": search(home, one("q"))}
        if route == "/api/ashares/stock":
            code = one("code").upper()
            if not CODE_RE.match(code):
                return 400, {"error": "a code like 600519.SH"}
            return 200, stock(home, code)
    except ImportError as exc:
        return 500, {"error": f"needs the quant extra (pandas, pyarrow): {exc}"}
    return 404, {"error": "unknown route"}


BODY = r"""<style>
  .fam { margin-top: 14px; } .fam h3 { font-size: 14px; margin: 0 0 6px; }
  .pass { color: var(--green); font-weight: 700; } .fail { color: var(--muted); }
  .bar2 { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .bar2 .input { width: 260px; height: 32px; }
  .found button { display: block; width: 100%; text-align: left; }
  td.r { text-align: right; font-variant-numeric: tabular-nums; }
  .rank { display: inline-block; height: 8px; background: var(--accent); border-radius: 4px; vertical-align: middle; margin-right: 6px; }
</style>
<div class="layout">
  <aside>
    <div class="label">A shares</div>
    <button class="item" data-view="library"><span class="t">Factor library</span><span class="m">26 factors, 7 families; Tushare's data</span></button>
    <div class="label" style="margin-top:14px">Stock</div>
    <input id="q" class="input full" placeholder="code or name, e.g. 600519 or 茅台">
    <div id="found" class="found" style="margin-top:6px"></div>
  </aside>
  <main id="detail" class="wraps"><div class="card muted">Loading…</div></main>
</div>
<script>
__COMMON_JS__
const pct = (v, d = 1) => v == null ? "–" : (v * 100).toFixed(d) + "%";
const n2 = (v, d = 2) => v == null ? "–" : Number(v).toFixed(d);
const big = v => v == null ? "–" : Math.abs(v) >= 1e8 ? (v / 1e8).toFixed(2) + " 亿" : Math.abs(v) >= 1e4 ? (v / 1e4).toFixed(1) + " 万" : String(v);
const rankBar = r => r == null ? "–" : `<span class="rank" style="width:${Math.round(r * 60)}px"></span>${(r * 100).toFixed(0)}`;
const at = q => history.replaceState(null, "", "/ashares" + (q ? "?" + q : ""));
const el = () => document.getElementById("detail");

async function showLibrary() {
  at("view=library");
  const L = await fetch("/api/ashares/library").then(x => x.json());
  if (L.error) { el().innerHTML = `<div class="card err">${esc(L.error)}</div>`; return; }
  if (!L.catalogue) { el().innerHTML = `<div class="card err">No factor catalogue yet: sophie-pipeline's china-factors job writes it (cn_factors/zoo_v1_ts/catalogue.json).</div>`; return; }
  const z = f => f.zoo ? `${pct(f.zoo.lead)} <span class="muted">(t ${n2(f.zoo.t, 1)})</span>` : "–";
  const z17 = f => f.zoo ? `${pct(f.zoo.lead17)} <span class="muted">(t ${n2(f.zoo.t17, 1)})</span>` : "–";
  const COLS = [
    {name: "Factor", html: f => `<code>${esc(f.name)}</code>`}, {name: "Formula", html: f => esc(f.formula)},
    {name: "Source", html: f => esc(f.source)}, {name: "Data (Tushare)", html: f => `<span class="muted">${esc(f.data)}</span>`},
    {name: "Known", html: f => `<span class="muted">${esc(f.known)}</span>`},
    {name: "Lead 2007+", html: z}, {name: "Lead 2017+", html: z17},
    {name: "Alone", html: f => f.zoo ? (f.zoo.passes ? `<span class="pass">passes</span>` : `<span class="fail">fails</span>`) : "–"},
    {name: "Coverage", html: f => f.coverage == null ? "–" : pct(f.coverage, 0)},
  ];
  const fams = Object.entries(L.catalogue.families).map(([fam, names]) => {
    const rows = L.factors.filter(f => f.family === fam), zf = (L.families.find(x => x.name === fam) || {}).zoo || {};
    return `<div class="fam"><h3>${esc(fam)} <span class="muted" style="font-weight:400">${zf.lead != null ? `family: ${pct(zf.lead)} (t ${n2(zf.t, 1)}), from 2017 ${pct(zf.lead17)} (t ${n2(zf.t17, 1)})` : ""}</span></h3>${tableHtml(COLS, rows)}</div>`;
  }).join("");
  const SRC = [{name: "Folder", html: s => `<code>${esc(s.folder)}</code>`}, {name: "Holds", html: s => esc(s.holds)}, {name: "Used for", html: s => esc(s.for)},
    {name: "Days on disk", num: true, html: s => s.files ? esc(s.files) : `<span class="muted">none</span>`}, {name: "From – to", html: s => s.files ? `${esc(s.first)} – ${esc(s.last)}` : "–"}];
  const m = L.mix;
  el().innerHTML = `<div class="card"><strong style="font-size:17px">China factor library</strong> <span class="muted">set version 1, ${L.factors.length} factors · CSI 300 + 500 · high values are bought</span>` +
    kpis([["the mix (All), lead 2007+", m ? pct(m.lead) : "–"], ["t", m ? n2(m.t, 1) : "–"], ["lead 2017+", m ? pct(m.lead17) : "–"], ["t from 2017", m ? n2(m.t17, 1) : "–"],
          ["build", L.built ? String(L.meta.last) : "not yet"]]) +
    `<div class="muted" style="font-size:12.5px;margin-top:8px">${esc(L.catalogue.rules.rank)}. Family: ${esc(L.catalogue.rules.family)}. All: ${esc(L.catalogue.rules.All)}. Screen: ${esc(L.catalogue.rules.trouble)}.` +
    ` Leads are the zoo's (best fifth against the same stocks, after costs)${L.zoo_found ? "" : " — not found (CN_ZOO_TABLE)"}. None of the 26 passes alone.</div>${fams}</div>` +
    `<div class="card"><div class="label">Tushare data beside the factors</div>${tableHtml(SRC, L.sources)}</div>` +
    `<div class="card"><div class="label">Tushare's chart indicators (stk_factor_pro): 74, computable from daily × adj_factor, not downloaded</div>` +
    Object.entries(L.indicators).map(([g, s]) => `<div style="margin-top:6px"><strong>${esc(g)}:</strong> <span class="muted">${esc(s)}</span></div>`).join("") + `</div>`;
}

async function showStock(code) {
  at("code=" + encodeURIComponent(code));
  el().innerHTML = `<div class="card muted">Reading ${esc(code)}…</div>`;
  const S = await fetch("/api/ashares/stock?code=" + encodeURIComponent(code)).then(x => x.json());
  if (S.error) { el().innerHTML = `<div class="card err">${esc(S.error)}</div>`; return; }
  const w = S.who, sec = S.sectors.find(s => !s.out_date) || S.sectors[S.sectors.length - 1] || {};
  const last = S.monthly[S.monthly.length - 1] || {};
  const FAMS = Object.keys(last).filter(k => k !== "month_end" && k !== "safe" && k !== "All");
  const head = `<div class="card"><strong style="font-size:18px">${esc(w.name || code)}</strong> <span class="muted">${esc(code)} · ${esc(sec.l1_name || w.industry || "")}${sec.l2_name ? " / " + esc(sec.l2_name) : ""}` +
    ` · listed ${esc(w.list_date || "?")}${w.delist_date && w.delist_date !== "None" ? " · delisted " + esc(w.delist_date) : ""}</span>` +
    kpis([["mix rank (All), " + (last.month_end || "–"), last.All == null ? "–" : (last.All * 100).toFixed(0)], ...FAMS.slice(0, 4).map(f => [f.replace("family_", "").replace("_", " "), last[f] == null ? "–" : (last[f] * 100).toFixed(0)]),
           ["safe", last.safe == null ? "–" : last.safe ? "yes" : "no (trouble screen)"]]) +
    `<div class="muted" style="font-size:12.5px;margin-top:6px">Index: ${S.member.map(m => `${esc(m.index)} ${esc(m.first)} – ${esc(m.last)}`).join("; ") || "never in CSI 300 or 500"}` +
    (S.names.length > 1 ? ` · names: ${S.names.map(n => esc(n.name)).join(" → ")}` : "") + ` · factor values from ${esc(S.values_from || "nowhere yet")}</div></div>`;
  const price = S.price.length ? `<div class="card"><div class="label">Price: adjusted close, on qlib's own scale (its level is not the quoted price; the moves are)</div>${chartHtml({title: "close", dates: S.price.map(p => p.date), series: [{name: "close", values: S.price.map(p => p.close)}]})}</div>` : "";
  const mix = S.monthly.length ? `<div class="card"><div class="label">Ranks by month (100 = the best of the month)</div>${chartHtml({title: "ranks", unit: "", dates: S.monthly.map(m => m.month_end),
      series: [{name: "All", values: S.monthly.map(m => m.All == null ? null : m.All * 100)}, ...FAMS.slice(0, 3).map(f => ({name: f.replace("family_", ""), values: S.monthly.map(m => m[f] == null ? null : m[f] * 100)}))]})}</div>` : "";
  const FACT = [{name: "Factor", html: f => `<code>${esc(f.name)}</code>`}, {name: "Family", html: f => esc(f.family)}, {name: "Value", html: f => `<span class="r">${n2(f.value, 4)}</span>`},
    {name: "Rank (of 100)", html: f => rankBar(f.rank)}];
  const facts = S.latest.length ? `<div class="card"><div class="label">Factors at ${esc(last.month_end || "")}</div>${tableHtml(FACT, S.latest)}</div>` : `<div class="card muted">No factor values for ${esc(code)} (not a CSI 300 / 500 member in the table).</div>`;
  const cyq = S.cyq.length ? `<div class="card"><div class="label">Cost distribution (cyq_perf, an estimate): share of holders in profit</div>${chartHtml({title: "winner rate", unit: "%", dates: S.cyq.map(c => c.date),
      series: [{name: "winner_rate", values: S.cyq.map(c => c.winner_rate)}]})}<div class="muted" style="font-size:12px">Newest: average cost ${n2((S.cyq[S.cyq.length - 1] || {}).weight_avg)}, 5%–95% of holders between ${n2((S.cyq[S.cyq.length - 1] || {}).cost_5pct)} and ${n2((S.cyq[S.cyq.length - 1] || {}).cost_95pct)}.</div></div>` : "";
  const REP = [{name: "Quarter", html: r => esc(r.quarter)}, {name: "First published", html: r => esc(r.published)}, {name: "Revenue (yuan, to date)", html: r => big(r.revenue)}, {name: "Profit to owners", html: r => big(r.profit)}];
  const reps = S.reports.length ? `<div class="card"><div class="label">Reports as first published</div>${tableHtml(REP, S.reports)}</div>` : "";
  el().innerHTML = head + mix + facts + price + cyq + reps;
}

let T = null;
document.getElementById("q").oninput = e => { clearTimeout(T); T = setTimeout(async () => {
  const r = await fetch("/api/ashares/search?q=" + encodeURIComponent(e.target.value)).then(x => x.json());
  document.getElementById("found").innerHTML = (r.found || []).map(s => `<button class="item" data-code="${esc(s.code)}"><span class="t">${esc(s.name)}</span><span class="m">${esc(s.code)} · ${esc(s.industry || "")}${s.status === "D" ? " · delisted" : ""}</span></button>`).join("");
}, 250); };
document.querySelector(".layout").addEventListener("click", e => {
  const b = e.target.closest("[data-code],[data-view]");
  if (!b) return;
  if (b.dataset.code) showStock(b.dataset.code); else showLibrary();
});
const Q = new URLSearchParams(location.search);
if (Q.get("code")) showStock(Q.get("code")); else showLibrary();
</script>
"""


def tab():
    from sophie_code.extensions.viewer import ViewerTab

    return ViewerTab(name="A shares", path="/ashares", body=lambda: BODY, api_prefix="/api/ashares", api=api, shared_header=True)
