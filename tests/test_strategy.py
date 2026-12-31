"""Factor strategies offline: the record (STRATEGY.md), the factor_strategy tool's stages with the runner and the
factor report swapped for fakes, and the Factors tab's API."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from sophie_factor_research import plugin, strategy, viewer

BASE = {"engine": "qlib_ls", "data": "sp500_qlib", "start": "2006-01-01", "end": "2026-12-23",
        "params": {"factors": ["rev_1m"], "quantile": 0.2, "filters": {"min_price": 2}}}
KILL = [{"metric": "sharpe", "op": ">", "value": 0.5}]
M = {"ic_mean": 0.01, "ic_t": 0.9, "q5_minus_q1": 0.002, "long_leg_ann": 0.11, "short_leg_ann": 0.09, "beta": 0.1,
     "cagr": 0.02, "sharpe": 0.3, "psr": 0.8, "max_drawdown": -0.2, "avg_turnover": 2.0}


class FakeStore:
    def __init__(self):
        self.runs = {}
        self.curves = {}

    def get(self, rid):
        return self.runs.get(rid)

    def equity(self, rid):
        return self.curves.get(rid)


_REPORTS: list[dict] = []  # the params each factor report was run with


def _env(tmp_path, monkeypatch):
    """A SOPHIE-like home: settings with a project, a QuantHome-like object, fake runner and report."""
    from sophie_code.quant import runner

    from sophie_factor_research.ls import report as rep_mod

    home_dir = tmp_path / "home"
    settings = SimpleNamespace(home=home_dir, project="p1")
    qhome = SimpleNamespace(root=home_dir / "quant", data_dir=tmp_path / "big")
    store = FakeStore()
    calls = []
    calls_report = _REPORTS
    calls_report.clear()

    def fake_run(h, spec, project=None):
        rid = f"{len(calls):012x}"
        calls.append((spec, project))
        oos = {"sharpe": 0.7, "cagr": 0.03, "total_return": 0.2, "psr": 0.9, "max_drawdown": -0.1} if spec.get("oos_start") else {}
        rec = {"run_id": rid, "name": spec["name"], "spec": spec, "metrics": {**M, "out_of_sample": oos},
               "warnings": ["survivors only: test"]}
        store.runs[rid] = rec
        import numpy as np
        import pandas as pd
        days = pd.bdate_range(spec["start"], spec["end"])[:500]
        r = np.random.default_rng(len(calls)).normal(0.0003 * len(calls), 0.01, len(days))
        store.curves[rid] = pd.Series(1e6 * np.cumprod(1 + r), index=days)
        return rec

    def fake_report(h, ds, params, start, end, force=False):
        calls_report.append(params)
        out = qhome.root / "factor_reports" / "abcdefabcdef"
        out.mkdir(parents=True, exist_ok=True)
        rep = {"factors": {"rev_1m": {"ic_mean": 0.008, "ic_t": 0.75, "ic_hit": 0.5, "q5_minus_q1": 0.002,
                                      "rank_autocorr": 0.01, "about": "reversal"}},
               "start": start, "end": end, "periods": 10, "market": "sp500", "rebalance": "M", "lag": 1, "horizons": [21]}
        (out / "report.json").write_text(json.dumps(rep))
        return out, {**rep, "id": "abcdefabcdef"}

    monkeypatch.setattr(runner, "run_spec", fake_run)
    monkeypatch.setattr(runner, "check_spec", lambda h, s: [])  # the stand-in runs: nothing to check
    monkeypatch.setattr(rep_mod, "run_report", fake_report)
    fake = type("RunStore", (), {"__new__": lambda cls, h: store, "open": staticmethod(lambda h: store)})
    monkeypatch.setattr("sophie_code.quant.store.RunStore", fake)
    monkeypatch.setattr("sophie_code.quant.datasets.get", lambda h, name: SimpleNamespace(name=name, path="x"))
    tool = {t.name: t for t in plugin.make_tools(qhome, settings)}["factor_strategy"]
    return tool, calls, store, home_dir


def test_strategy_tool_runs_the_stages_and_writes_the_record(tmp_path, monkeypatch):
    tool, calls, store, home_dir = _env(tmp_path, monkeypatch)
    assert "No factor strategies" in tool.invoke({"action": "list"})
    bad = tool.invoke({"action": "create", "name": "x1", "hypothesis": "h" * 30, "base": {**BASE, "engine": "qlib"},
                       "kill": KILL, "holdout_start": "2020-01-01"})
    assert bad.startswith("Error: a factor strategy's base spec uses engine qlib_ls")
    out = tool.invoke({"action": "create", "name": "rev-test", "hypothesis": "Short-term reversal earns a spread in large caps.",
                       "base": BASE, "variants": {"rev": {}, "rev_lowvol": {"factors": ["rev_1m", "lowvol_60"]}},
                       "kill": KILL, "holdout_start": "2020-01-01"})
    assert "set up" in out and "Next: factor_strategy(action='in_sample'" in out
    folder = home_dir / "projects" / "p1" / "strategies" / "rev-test"
    assert json.loads((folder / "strategy.json").read_text())["kind"] == "factor"
    out = tool.invoke({"action": "in_sample", "name": "rev-test"})
    assert "to 2019-12-31" in out and len(calls) == 2 and all(c[1] == "p1" for c in calls)
    assert calls[1][0]["params"]["factors"] == ["rev_1m", "lowvol_60"] and calls[0][0]["end"] == "2019-12-31"
    assert _REPORTS[-1]["filters"] == BASE["params"]["filters"]  # the report ranks the backtest's universe
    rec = (folder / "STRATEGY.md").read_text()
    assert "In-sample only (2 variant(s) to 2019-12-31)" in rec and "Single-factor research, in-sample" in rec
    assert "| rev_lowvol |" in rec and "Legs are each basket's own annual return" in rec
    out = tool.invoke({"action": "holdout", "name": "rev-test", "variant": "rev"})
    assert out.startswith("Holdout ACCEPTED") and calls[-1][0]["oos_start"] == "2020-01-01"
    assert "best of 2 trial(s), Deflated Sharpe" in out
    sel = json.loads((home_dir / "projects" / "p1" / "strategies" / "rev-test" / "strategy.json").read_text())["selection"]
    assert sel["n_trials"] == 2 and 0 <= sel["dsr_in_sample"] <= 1 and set(sel["annual_sharpe_in_sample"]) == {"rev", "rev_lowvol"}
    assert tool.invoke({"action": "holdout", "name": "rev-test", "variant": "rev_lowvol"}).startswith("Error:")
    rec = tool.invoke({"action": "report", "name": "rev-test"})
    for part in ("## Summary", "**Accepted** on the holdout", "## Hypothesis", "## Kill criteria", "## Data", "## Factors",
                 "## Model", "## Filter", "## Portfolio", "## Costs and execution", "## Holdout", "| sharpe > 0.5 |",
                 "Selection: `rev` was the best of 2 trial(s)",
                 "## Warnings and caveats", "survivors only: test", "## Paper trading", "## Changelog"):
        assert part in rec, part
    assert "rev-test [accepted]" in tool.invoke({"action": "list"})


def test_factors_tab_api(tmp_path, monkeypatch):
    tool, calls, store, home_dir = _env(tmp_path, monkeypatch)
    tool.invoke({"action": "create", "name": "rev-test", "hypothesis": "Short-term reversal earns a spread in large caps.",
                 "base": BASE, "kill": KILL, "holdout_start": "2020-01-01"})
    tool.invoke({"action": "in_sample", "name": "rev-test"})
    rid = next(iter(store.runs))
    run_dir = home_dir / "quant" / "runs" / rid
    run_dir.mkdir(parents=True)
    (run_dir / "report.csv").write_text("date,equity,ls_ret,long_ret,short_ret,cost,borrow,bench\n"
                                       "2020-01-02,1000000,0,0.01,0.005,0,0,0.002\n2020-01-03,1005000,0.005,0.0,0.01,0,0,0.0\n")
    (run_dir / "ic.csv").write_text(",rank_ic\n2020-01-31,0.05\n2021-01-29,-0.02\n")
    (run_dir / "quantiles.csv").write_text(",Q1,Q2,Q3,Q4,Q5\n2020-01-31,0.01,0.01,0.02,0.02,0.03\n")
    (run_dir / "periods.csv").write_text("date,trade_date,n_long,n_short,turnover,long_ret,short_ret\n2020-01-31,2020-02-03,90,90,2.0,0.01,0.0\n")
    (run_dir / "result.json").write_text(json.dumps({"metrics": M, "notes": [], "warnings": ["w1"]}))
    code, data = viewer.api("/api/factors", {}, home_dir, None)
    assert code == 200 and data["strategies"][0]["id"] == "p1/rev-test" and len(data["layers"]) == 7
    assert viewer.api("/api/factors", {"project": ["another"]}, home_dir, None)[1]["strategies"] == []
    assert viewer.api("/api/factors", {"project": ["../x"]}, home_dir, None)[0] == 400
    assert viewer.project_studies(home_dir, "p1")[0]["href"] == "/factors?project=p1&id=p1/rev-test" and viewer.tab().kind == "factors"
    code, one = viewer.api("/api/factors/one", {"id": ["p1/rev-test"]}, home_dir, None)
    assert code == 200 and one["strategy"]["name"] == "rev-test" and "## Summary" in one["record"]
    assert one["report"]["factors"]["rev_1m"]["ic_mean"] == pytest.approx(0.008)
    code, run = viewer.api("/api/factors/run", {"id": [rid]}, home_dir, None)
    assert code == 200 and run["long"][-1][1] == pytest.approx(1.01) and run["quintiles"]["Q5"] == pytest.approx(0.03)
    assert run["ic"][0] == ["2020-01-31", 0.05] and run["periods"][0]["n_long"] == 90
    assert run["warnings"] == ["survivors only: test", "w1"] and run["metrics"]["cagr"] == pytest.approx(0.02)  # merged from the run store
    assert run["params"]["factors"] == ["rev_1m"]  # the charted run's own spec, for the strip
    assert viewer.api("/api/factors/one", {"id": ["../etc"]}, home_dir, None)[0] == 400
    assert viewer.api("/api/factors/run", {"id": ["nothex"]}, home_dir, None)[0] == 400
    assert viewer.api("/api/factors/one", {"id": ["p1/nope"]}, home_dir, None)[0] == 404


def test_layer_texts_are_shared_and_complete():
    keys = [k for k, _, _ in strategy.LAYERS]
    assert keys == ["data", "factors", "model", "filter", "portfolio", "backtest", "paper"]
    assert all(len(t) > 40 for _, _, t in strategy.LAYERS)


def test_walk_forward_action(tmp_path, monkeypatch):
    tool, calls, store, home_dir = _env(tmp_path, monkeypatch)
    seen = {}

    def fake_walk(home, spec, grid, tr, te, objective="sharpe", project=None):
        seen.update(spec=spec, grid=grid, tr=tr, te=te, project=project)
        return {"windows": [{"train": "2006-2010", "test": "2011-2012", "best_params": {"quantile": 0.1}, "is_sharpe": 0.4,
                             "oos_sharpe": 0.1, "run_id": "abcabcabcabc"}],
                "oos": {"trades": 0, "total_return": 0.05, "ann_vol": 0.1}, "stable": {"distinct_winners": 1, "windows": 1}, "oos_trades": None}

    monkeypatch.setattr("sophie_code.quant.walkforward.walk_forward", fake_walk)
    tool.invoke({"action": "create", "name": "wf-test", "hypothesis": "Reversal is stable across quantiles in large caps.",
                 "base": BASE, "kill": KILL, "holdout_start": "2020-01-01", "grid": {"quantile": [0.1, 0.2]}})
    out = tool.invoke({"action": "walk_forward", "name": "wf-test", "train_years": 5, "test_years": 2})
    assert "train 2006-2010 -> test 2011-2012" in out and "1 distinct winner(s)" in out
    assert seen["spec"]["end"] == "2019-12-31" and seen["grid"] == {"quantile": [0.1, 0.2]} and seen["project"] == "p1"
    rec = tool.invoke({"action": "report", "name": "wf-test"})
    assert "## Walk-forward (variant `base`, before the holdout)" in rec and "| 2006-2010 | 2011-2012 |" in rec


def test_explain_flow_source_save_record_and_tab(tmp_path, monkeypatch):
    from sophie_factor_research import explain

    tool, calls, store, home_dir = _env(tmp_path, monkeypatch)
    tool.invoke({"action": "create", "name": "ex-test", "hypothesis": "Reversal earns a spread in large caps, after costs.",
                 "base": BASE, "kill": KILL, "holdout_start": "2020-01-01"})
    out = tool.invoke({"action": "explain", "name": "ex-test"})
    folder = home_dir / "projects" / "p1" / "strategies" / "ex-test"
    src = (folder / "EXPLAIN.md").read_text()
    assert "## The layers of a factor long/short strategy" in src and "**Rank IC:**" in src and "## The record" in src
    assert "nlm_add_source" in out and explain.PROMPTS["critique"] in out and "save_explanation" in out
    assert tool.invoke({"action": "save_explanation", "name": "ex-test", "kind": "summary", "text": "x"}).startswith("Error")
    out = tool.invoke({"action": "save_explanation", "name": "ex-test", "kind": "briefing", "text": "The strategy buys losers."})
    assert "Still to do: critique, audio" in out and (folder / "notebooklm" / "briefing.md").is_file()
    assert tool.invoke({"action": "save_explanation", "name": "ex-test", "kind": "audio", "text": str(tmp_path / "nope.mp3")}).startswith("Error")
    audio = home_dir / "projects" / "p1" / "notebooklm" / "nb" / "audio" / "overview.mp3"
    audio.parent.mkdir(parents=True)
    audio.write_bytes(b"ID3")
    tool.invoke({"action": "save_explanation", "name": "ex-test", "kind": "audio", "text": str(audio)})
    tool.invoke({"action": "save_explanation", "name": "ex-test", "kind": "critique", "text": "Survivorship is the main gap."})
    rec = (folder / "STRATEGY.md").read_text()
    assert "## NotebookLM explanations" in rec and "### Briefing (NotebookLM" in rec and "The strategy buys losers." in rec
    code, one = viewer.api("/api/factors/one", {"id": ["p1/ex-test"]}, home_dir, None)
    assert code == 200 and one["explained"]["critique"]["text"].startswith("Survivorship")
    assert one["explained"]["audio"]["project_path"] == "nb/audio/overview.mp3" and one["project"] == "p1"


def test_tab_script_has_no_code_hidden_after_a_line_comment():
    """A // comment pasted into the middle of a line silently disables the code after it (it broke the whole tab
    once: `const ic` vanished). Every line of the page script that holds a // comment ends with that comment."""
    import re

    script = viewer.BODY.split("<script>", 1)[1]
    for line in script.splitlines():
        m = re.search(r"(?<![:\\\\\"'`])//", line)
        if m:
            after = line[m.start():]
            assert not re.search(r"\b(const|let|var)\s+\w+\s*=|\breturn\s*[\[(\"`]", after), line


def test_a_strategy_on_another_dataset_does_not_borrow_the_panels_data(tmp_path, monkeypatch):
    st = strategy.FactorStrategy.create(tmp_path / "s", "cn", "Last month's losers beat its winners in A-shares, because retail traders overreact.",
                                        {"engine": "qlib_ls", "data": "cn_qlib", "start": "2010-01-01",
                                         "end": "2026-12-21", "params": {"market": "csi300"}}, {}, KILL, "2021-01-01")
    assert not strategy.on_panel(st)
    panel = {"hash": "PANELHASH", "counts": {"symbols_with_prices": 600}}
    text = strategy.render(st, FakeStore(), panel, data_about="China A-shares, CSI 300")
    assert "PANELHASH" not in text and "The point-in-time S&P 500 panel" not in text and "`cn_qlib`: China A-shares" in text

def test_a_study_waits_for_the_research_steps_before_it(tmp_path):
    from types import SimpleNamespace

    from sophie_code.projects.store import ProjectStore
    from sophie_code.quant.home import QuantHome

    from sophie_factor_research.plugin import make_tools

    home = tmp_path / "home"
    ps = ProjectStore(home)
    ps.create("idea")
    ps.update("idea", kind="factors", step=2)
    settings = SimpleNamespace(home=home, project="idea", wiki_dir=None, self_wiki_dir=None)
    qhome = QuantHome(root=home / "quant", data_dir=home / "quant" / "data", qlib_python=home)
    tool = {t.name: t for t in make_tools(qhome, settings)}["factor_strategy"]
    assert "is at step 2 of" in tool.invoke({"action": "create", "name": "early"})
    ps.update("idea", step=5)
    assert "is at step" not in tool.invoke({"action": "create", "name": "early"})  # refused for other reasons, not for the step
