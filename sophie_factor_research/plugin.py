"""SOPHIE plugin entry point (`sophie_code.plugins` group, name `factor`): the factor research tools. Needs SOPHIE's
plugin kit 1 (v0.28.0); off when the quant extra is missing (the panel registers datasets through sophie_code.quant)."""

from __future__ import annotations

from sophie_factor_research.panel import paths
from sophie_factor_research.panel.sources import SourceError
from sophie_factor_research.panel.sync import format_status, last_status, rebuild_qlib, register_with_sophie, sync_equity_panel

PROMPT = """## Factor research (S&P 500 equity panel, qlib_ls)
A new idea follows the nine research steps (`research/rules` in your own wiki): the question, how others did it, the choice and the data check come first, in the project's plan and methods pages; the order below is steps 5 to 7.
Order for a factor long/short study: `equity_panel_status` -> `factor_report` (single factors: is each real?) -> `backtest_guide("qlib_ls")` -> a `factor_strategy` (create with a hypothesis and kill criteria -> in_sample -> ONE holdout -> report), or a quick `backtest` with engine qlib_ls and an oos_start. A factor (qlib_ls) strategy is always `factor_strategy`, never `option_study` (that is for option strategies). In a project with the `factor-ls-protocol` skill, read and follow it. Report rank IC, quintiles, legs, beta, then return after costs, with every warning and the pass gate, and the factor attribution (alpha after Fama-French + momentum; `factor_data_sync` builds its data once). The guide lists the models (composite, ic_weighted, lgbm), filters, sector options and the optimizer. The record (STRATEGY.md) and the viewer's Factors tab show the strategy layer by layer.
Factor and long/short stock research reads the equity panel: datasets sp500_bars, sp500_fund, sp500_membership, and the qlib folder sp500_qlib built from them. Call `equity_panel_status` before such work; `equity_panel_sync` rebuilds the panel. Its prices are survivors only (no delisted stocks): say so with every result. EDGAR fundamentals need SEC_USER_AGENT in .env: a contact only the user gives (config_set); never guess one.
What institutional managers hold (Form 13F): `holdings_13f` reads the quarterly watchlist of the firms the user follows, `holdings_13f_sync` refreshes it. Positions are up to 4.5 months old and shorts are not reported: say so, and never present the list as a buy signal or a tested strategy. The firm list is the user's private file (firms.toml): never copy it into a repo or a published page. `holdings_13f_follow` shows the rolling test of copying the filers with the best past records, how many beat the market and for how long: give its verdict (passed or failed) before any of its holdings. `holdings_13f_paper` keeps a forward test on paper of chosen filers beside random ones: call it the day after each filing deadline, and never read a short record as skill."""

ASK_BEFORE = ["equity_panel_sync", "holdings_13f_sync"]

# shared by both tools and the CLI: how the panel becomes something the qlib engines read
NEXT_QLIB = ('Next: quant_setup("build_qlib_data", dataset="sp500_bars", fundamentals="sp500_fund", '
             'membership="sp500_membership", name="sp500_qlib", overwrite=True) builds the qlib folder (market '
             '"sp500" = point-in-time members, $sector, each fundamental as $<field>).')


def make_tools(home, settings=None) -> list:
    """home: SOPHIE's QuantHome (its data_dir holds the panel); settings: SOPHIE's (the open project, for strategies)."""
    from langchain_core.tools import tool

    panel, sync_dir = paths(home.data_dir)

    @tool
    def equity_panel_status() -> str:
        """What the S&P 500 equity panel holds (prices, membership, sectors, EDGAR fundamentals), when it was built,
        what cleaning dropped or flagged, and what is missing. Read-only, no network."""
        m = last_status(sync_dir)
        return format_status(m) + ("\nNext: equity_panel_sync to build it." if not m else "\n" + NEXT_QLIB)

    @tool
    def equity_panel_sync(limit: int = 0, fundamentals: bool = True, rebuild: bool = True) -> str:
        """Rebuild the S&P 500 equity panel from free sources: membership history (fja05680/sp500), GICS sectors
        (Wikipedia), adjusted daily prices since 2005 (yfinance), point-in-time fundamentals (SEC EDGAR, by filing
        date; needs SEC_USER_AGENT in SOPHIE's .env, set by the user). Cleans, publishes atomically, registers the
        datasets sp500_bars / sp500_fund / sp500_membership. limit=N: a trial on the first N of today's members.
        fundamentals=False: skip EDGAR. rebuild=True (default) also rebuilds the qlib folder sp500_qlib, so the
        engines read the new data at once. About 2 minutes; the first EDGAR pass of a week takes about 10."""
        try:
            m = sync_equity_panel(limit=limit or None, fundamentals=fundamentals, log=lambda *_: None,
                                  panel=panel, sync_dir=sync_dir)
        except SourceError as exc:
            return (f"Failed: {exc}\nNext: tell the user; SEC access needs SEC_USER_AGENT, which they set "
                    "themselves; or sync again with fundamentals=False.")
        names = register_with_sophie(home, panel, sync_dir)
        if rebuild and not limit:  # a trial panel (limit) never replaces the qlib folder the studies use
            return (f"{format_status(m)}\nRegistered datasets: {', '.join(names)}.\n{rebuild_qlib(home)}\n"
                    "Next: rerun what needs the new days (a backtest's cache is keyed by the data, so it recomputes).")
        return f"{format_status(m)}\nRegistered datasets: {', '.join(names)}.\n{NEXT_QLIB}"

    @tool
    def factor_data_sync(status_only: bool = False) -> str:
        """Build (or refresh) the `us_factors` dataset from the free factor files already on disk (Ken French FF5 +
        momentum, AQR QMJ/BAB, the JKP themes; SOPHIE_QUANT_DATA/external_factors, no network) and register it.
        qlib_ls backtests then attribute the book to known factors (`attribution`) and can use a factor set as the
        optimizer's risk model. status_only=True: what the dataset holds, each column's last day."""
        from sophie_factor_research import external

        if status_only:
            return external.status(home)
        try:
            m = external.build(external.source_dir(home), log=lambda *_: None)
        except FileNotFoundError as exc:
            return f"Failed: {exc}\nNext: tell the user which files are missing; downloading them is a manual step."
        external.register(home, m)
        return (external.status(home) + "\nNext: backtests with engine qlib_ls now report `attribution` (capm, ff5_mom by "
                "default); a factor set (capm, ff3, ff5_mom, aqr, jkp_themes) can be the optimizer's risk_model.")

    @tool
    def holdings_13f(firm: str = "", status_only: bool = False) -> str:
        """The 13F watchlist: what each followed investment firm bought, added, cut and sold in its last quarterly
        filing, how patient it is (share of last year's book still held), and the stocks several of them hold.
        firm="name": every position of one firm. status_only=True: what is stored and the next filing deadline.
        Read-only, no network."""
        from sophie_factor_research.form13f import sync as f13
        from sophie_factor_research.form13f import watchlist

        if status_only:
            return f13.status(home) + "\nNext: holdings_13f for the watchlist, holdings_13f_sync to refresh it."
        w = f13.saved(home)
        if w is None:
            return f13.status(home) + "\nNext: holdings_13f_sync builds the watchlist (the user needs a firms.toml first)."
        try:
            return watchlist.to_text(w, firm) + "\nNext: " + ("read the filing or the company's own reports before any view."
                                                              if firm else 'holdings_13f(firm="...") for one firm in detail.')
        except ValueError as exc:
            return f"Error: {exc}"

    @tool
    def holdings_13f_sync(download: bool = True, freeze: bool = False) -> str:
        """Refresh the 13F watchlist from free SEC data: new quarterly files (about 100 MB each; nine on the first
        run), the followed firms' newest filings straight from EDGAR, tickers from OpenFIGI, prices from yfinance.
        Needs SEC_USER_AGENT in SOPHIE's .env, set by the user, and their firms.toml. download=False: skip the
        quarterly files (enough on a deadline day). freeze=True: also save the quarter's watchlist for good, once,
        after the deadline; do it only when the user asks. First run about 5 minutes, later under one."""
        from sophie_factor_research.form13f import folder, watchlist
        from sophie_factor_research.form13f import sync as f13
        from sophie_factor_research.panel.sources import fetch_prices

        root = folder(home.data_dir)
        try:
            done = f13.sync(root, download=download, log=lambda *_: None)
            w, frozen = f13.publish(home, root, freeze=freeze, prices=fetch_prices)
        except (SourceError, ValueError) as exc:
            return f"Failed: {exc}\nNext: tell the user what is missing; the contact and the firm list are theirs to set."
        return "\n".join([f13.report(done), *([f"Frozen: {frozen}"] if frozen else []), watchlist.to_text(w),
                          'Next: holdings_13f(firm="...") for one firm in detail.'])

    @tool
    def holdings_13f_follow(rerun: bool = False) -> str:
        """Do 13F filers who beat the market keep beating it? The rolling test of a strategy that copies the filers with
        the best past records: its Sharpe against the market with settings chosen on the past only, every setting, how
        many filers win and for how many years (beside luck), and what it would hold now. Use for "which managers
        win consistently" or "how long do winners last". rerun=True: test again (about a minute, no network) after
        its inputs or follow.toml changed."""
        from sophie_factor_research.form13f import folder, follow

        try:
            r = follow.publish(home, folder(home.data_dir)) if rerun else follow.saved(home)
        except ValueError as exc:
            return f"Failed: {exc}\nNext: tell the user what is missing; README, \"Follow the winners\", says how the inputs are made."
        if r is None:
            return "No result yet.\nNext: holdings_13f_follow(rerun=True) runs the test."
        return follow.to_text(r) + ("\nNext: record it on paper (holdings_13f_sync, freeze) before any money." if r["passed"] else
                                    "\nNext: say that it failed; its holdings are not a recommendation. holdings_13f shows what the followed firms did.")

    @tool
    def holdings_13f_paper() -> str:
        """The paper record of copying chosen 13F filers (no real money): writes down each filer's largest stocks when a
        filing deadline has passed, refreshes prices, and shows every filer and group against the market. Use for "how is
        the paper record doing" or on the day after a 13F deadline. Safe to call any time: nothing is recorded twice or
        filled in later."""
        from sophie_factor_research.form13f import folder, paper

        try:
            r = paper.update(folder(home.data_dir))
        except (ValueError, SourceError) as exc:
            return f"Failed: {exc}\nNext: tell the user what is missing."
        return paper.to_text(r) + "\nNext: report it as a paper test, chosen filers beside the random ones. " + (
            "Call this again tomorrow for the filers not recorded." if r["errors"] else f"Call it again on or soon after {r['next_run']}.")

    @tool
    def factor_report(factors: list[str] | None = None, data: str = "sp500_qlib", start: str = "2006-01-01",
                      end: str = "", rebalance: str = "M", market: str = "sp500", benchmark: str = "",
                      filters: dict | None = None, neutralize: str = "none", force: bool = False) -> str:
        """Single-factor research before a backtest: for each factor (and their equal-weight composite) the rank IC
        with the next period's return, its t-stat and hit rate, IC at 1/5/21/63 days (decay), the top-minus-bottom
        quintile return, rank stability, and the most correlated pairs. factors: names from the registry (omit to
        list them all, with what each captures). data: a qlib folder dataset. market, benchmark, filters and
        neutralize as in the backtest spec (pass the same ones, or the report ranks a different universe). Takes
        about a minute; the same question is answered from disk (force=True reruns)."""
        from sophie_code.quant import datasets

        from sophie_factor_research.ls.report import format_report, run_report
        from sophie_factor_research.ls.worker.factors import FACTORS

        if not factors:
            rows = [f"- `{n}` ({'+' if f['sign'] > 0 else '-'}): {f['about']}; needs {', '.join(f['needs'])}"
                    for n, f in FACTORS.items()]
            return "Factors (sign: which end is expected to do better):\n" + "\n".join(rows) + \
                "\nNext: factor_report(factors=[...]) with the ones the data has (fundamentals need the EDGAR pass)."
        try:
            ds = datasets.get(home, data.strip().lower())
            last = end or _last_day(ds.path)
            params = {"factors": factors, "rebalance": rebalance, "market": market, "neutralize": neutralize}
            params.update({k: v for k, v in (("benchmark", benchmark), ("filters", filters)) if v})
            _, rep = run_report(home, ds, params, start, last, force=force)
        except (ValueError, KeyError, datasets.DatasetError) as exc:
            return f"Error: {exc}"
        except RuntimeError as exc:
            return f"Failed: {exc}"
        return format_report(rep)

    @tool
    def factor_strategy(action: str, name: str = "", hypothesis: str = "", base: dict | None = None,
                        variants: dict | None = None, kill: list | None = None, holdout_start: str = "",
                        variant: str = "", grid: dict | None = None, train_years: int = 5, test_years: int = 2,
                        objective: str = "sharpe", kind: str = "", text: str = "") -> str:
        """A factor long/short strategy (engine qlib_ls; option strategies use option_study instead), written down
        before it is tested and run in a fixed order. action:
        - list: the strategies and their stage
        - create: name, hypothesis (what should earn a spread and why), base (a qlib_ls backtest spec: engine
          "qlib_ls", data, start, end, params with factors...), variants ({label: param overrides}, e.g.
          {"mom": {"factors": ["mom_12_1"]}, "mom_rev": {"factors": ["mom_12_1", "rev_1m"]}}), kill (criteria for the
          holdout's out-of-sample numbers, e.g. [{"metric": "sharpe", "op": ">", "value": 0.5}, {"metric":
          "max_drawdown", "op": ">", "value": -0.2}]), holdout_start (nothing from here on is looked at until the holdout),
          grid (optional, for walk_forward: {param: [values]}, e.g. {"quantile": [0.1, 0.2, 0.3]})
        - in_sample: every variant to the day before holdout_start, plus a factor report on the same dates
        - walk_forward (optional, needs a grid): tune the grid on `train_years`, test on the next `test_years`, roll,
          all before holdout_start; `variant` (default the first); shows whether the choice is stable
        - holdout: ONE `variant` over the whole period with oos_start = holdout_start; the kill criteria decide;
          once per strategy, whatever the result
        - report: regenerate and show STRATEGY.md (also shown in the viewer's Factors tab)
        - explain: write EXPLAIN.md (the record plus a primer on reading it) as a NotebookLM source, and the steps:
          add it to the project's notebook, ask for a briefing and a risk critique, generate an audio overview
        - save_explanation: file NotebookLM's answer with the strategy: kind briefing | critique (text = the answer)
          or audio (text = the path nlm_artifacts copied the file to); shown in the record and the Factors tab
        The record lives in the open project's strategies/<name>/ (strategy.json + STRATEGY.md)."""
        from sophie_code.quant import runner
        from sophie_code.quant.store import RunStore

        from sophie_factor_research import strategy as fs
        from sophie_factor_research.ls.report import run_report

        if settings is None:
            return "Error: factor strategies need SOPHIE's settings (the plugin was loaded without them)"
        base_dir = fs.root(settings)
        project = getattr(settings, "project", None)
        store = RunStore(home)
        run = lambda spec: runner.run_spec(home, spec, project=project)  # noqa: E731
        check = lambda spec: runner.check_spec(home, spec) if hasattr(runner, "check_spec") else []  # noqa: E731 - every variant before saving or running
        try:
            if action == "list":
                rows = fs.FactorStrategy.list(base_dir)
                rows = [r for r in rows if r["kind"] == "factor"]
                if not rows:
                    return f"No factor strategies in {base_dir}. Next: factor_strategy(action='create', ...)."
                return "\n".join(f"- {r['name']} [{r['status']}] {r['hypothesis']}" for r in rows)
            if action == "create":
                from sophie_code.projects.steps import study_gate

                if no := study_gate(settings):
                    return no
                spec = dict(base or {})
                spec.setdefault("engine", "qlib_ls")
                if spec["engine"] != "qlib_ls":
                    return "Error: a factor strategy's base spec uses engine qlib_ls"
                if any("vs" in k for k in kill or []):
                    return 'Error: factor kill criteria compare with a value ({"metric": ..., "op": ..., "value": ...})'
                st = fs.FactorStrategy.create(base_dir, name, hypothesis, spec, variants or {}, kill or [], holdout_start,
                                              grid, check=check)
                fs.write_record(st, home, store)
                return (f"Strategy {st.data['name']} set up in {st.folder} ({len(st.data['variants'])} variant(s), holdout "
                        f"from {holdout_start}).\nNext: factor_strategy(action='in_sample', name='{st.data['name']}').")
            st = fs.FactorStrategy.load(base_dir, name)
            if st.data.get("kind") != "factor":
                return f"Error: {name} is not a factor strategy (kind {st.data.get('kind') or 'options'})"
            if action == "in_sample":
                ids = st.run_in_sample(run, check=check)
                factors = sorted({f for v in st.data["variants"] for f in
                                  (st.spec(v).get("params", {}).get("factors") or [])})
                if factors:
                    b = st.data["base"]
                    from sophie_code.quant import datasets

                    _, rep = run_report(home, datasets.get(home, b["data"]), {**{k: v for k, v in b.get("params", {}).items()
                                        if k in ("market", "benchmark", "rebalance", "lag", "filters", "neutralize")},
                                        "factors": factors},
                                        b["start"], st.in_sample_end)
                    st.data["factor_report"] = rep["id"]
                    st.log(f"factor report {rep['id']} on {len(factors)} factor(s), in-sample")
                    st.save()
                out = fs.write_record(st, home, store)
                rows = [f"- {v}: run {rid}" for v, rid in ids.items()]
                return ("In-sample runs (to " + st.in_sample_end + "):\n" + "\n".join(rows) +
                        f"\nRecord: {out}\nNext: compare the variants (factor_strategy(action='report', ...) shows the table), "
                        "choose ONE, then factor_strategy(action='holdout', variant=...). The holdout runs once.")
            if action == "walk_forward":
                from sophie_code.quant.walkforward import walk_forward

                def walk(spec, g, tr, te):
                    return walk_forward(home, spec, g, tr, te, objective=objective, project=project)

                res = st.run_walk_forward(walk, train_years, test_years, variant or None)
                out = fs.write_record(st, home, store)
                rows = [f"- train {w['train']} -> test {w['test']}: best {w['best_params']}, IS Sharpe "
                        f"{fs._fmt(w['is_sharpe'], '{:.2f}')}, OOS Sharpe {fs._fmt(w['oos_sharpe'], '{:.2f}')}" for w in res["windows"]]
                o = res["oos"]
                return ("Walk-forward (before the holdout):\n" + "\n".join(rows) +
                        f"\nStitched out of sample: total {fs._fmt(o.get('total_return'), '{:.1%}')}, vol "
                        f"{fs._fmt(o.get('ann_vol'), '{:.1%}')}; {res['stable']['distinct_winners']} distinct winner(s) in "
                        f"{res['stable']['windows']} windows.\nRecord: {out}\nNext: pick ONE variant (and settings) for the "
                        "holdout; a choice that changes every window is not a stable one.")
            if action == "holdout":
                if not variant:
                    return "Error: name the variant to hold out (one, chosen from the in-sample results)"
                v = st.run_holdout(variant, run, lambda *a: None)
                sel = fs.selection(st, store)
                if sel:
                    st.data["selection"] = sel
                    st.log(f"selection: best of {sel['n_trials']} trial(s), in-sample Deflated Sharpe "
                           f"{fs._fmt(sel['dsr_in_sample'], '{:.2f}')}")
                    st.save()
                out = fs.write_record(st, home, store)
                crit = "; ".join(f"{c['criterion']}: {'pass' if c['pass'] else 'fail'}" for c in v["criteria"])
                dsr_txt = (f" In-sample choice: best of {sel['n_trials']} trial(s), Deflated Sharpe "
                           f"{fs._fmt(sel['dsr_in_sample'], '{:.2f}')} (under 0.95 = within the luck of choosing)." if sel else "")
                return (f"Holdout {'ACCEPTED' if v['pass'] else 'REJECTED'} ({crit}).{dsr_txt} Record: {out}\n"
                        "Next: factor_strategy(action='report') to read the whole record, and the viewer's Factors tab to walk it layer "
                        "by layer. A new idea is a new strategy; factor strategies have no publishing step yet.")
            if action == "report":
                out = fs.write_record(st, home, store)
                return out.read_text(encoding="utf-8")[:6000]
            if action == "explain":
                from sophie_factor_research import explain

                return explain.next_steps(st, explain.write_source(st, home, store))
            if action == "save_explanation":
                from sophie_factor_research import explain

                path = explain.save(st, kind.strip().lower(), text)
                fs.write_record(st, home, store)
                left = [k for k in explain.KINDS if k not in st.data.get("explanations", {})]
                return (f"Saved the {kind} to {path}; the record and the Factors tab show it."
                        + (f" Still to do: {', '.join(left)}." if left else " All three explanations are saved."))
            return ("Error: action is one of list, create, in_sample, walk_forward, holdout, report, explain, "
                    "save_explanation")
        except (fs.StudyError, ValueError, KeyError) as exc:
            return f"Error: {exc}"
        except RuntimeError as exc:
            return f"Failed: {exc}"

    return [equity_panel_status, equity_panel_sync, factor_data_sync, holdings_13f, holdings_13f_sync, holdings_13f_follow, holdings_13f_paper, factor_report, factor_strategy]


def _last_day(qlib_root: str) -> str:
    from pathlib import Path

    days = (Path(qlib_root) / "calendars" / "day.txt").read_text().split()
    return days[-1] if days else ""


def load(ctx):
    from sophie_code.extensions.plugins import Plugin, needs, require_api
    from sophie_code.quant.home import QuantHome

    require_api(3, "sophie-factor-research")
    if not needs("duckdb"):  # the quant extra: the registry reads Parquet through it
        return None
    home = QuantHome.from_settings(ctx.settings)
    return Plugin(name="factor", tools=make_tools(home, ctx.settings), ask_before=list(ASK_BEFORE), prompt=PROMPT)
