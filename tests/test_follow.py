"""Following the winners (sophie_factor_research.form13f.follow), offline. Every filer and price here is made up."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from sophie_factor_research import plugin, viewer
from sophie_factor_research.form13f import folder, follow

CFG = {"tops": [0.05, 0.2], "horizons": [4, 8], "track": 4, "random_draws": 20, "min_funds": 2}


def _world(skill: float, seed=0, filers=40, quarters=22):
    """60 stocks; every quarter half of them (redrawn) drift up by `skill` a day. Filers 1-4 always hold those."""
    rng = np.random.default_rng(seed)
    ends = pd.date_range("2015-03-31", periods=quarters, freq="QE")
    days = pd.bdate_range("2015-01-01", ends[-1] + pd.Timedelta(days=100))
    names = [f"S{i:02d}" for i in range(60)]
    r = rng.normal(0.0003, 0.01, (len(days), 60)) + rng.normal(0, 0.006, len(days))[:, None]
    start = [days.searchsorted(p + pd.Timedelta(days=46), side="right") for p in ends] + [len(days)]
    rows = []
    for q, p in enumerate(ends):
        good = rng.permutation(60)[:30]
        r[start[q] + 1: start[q + 1] + 1, good] += skill
        for c in range(1, filers + 1):
            rows += [{"cik": c, "manager": f"Filer {c}", "period": p, "cusip": names[s], "ticker": names[s], "small": s % 2 == 0}
                     for s in rng.choice(good if c <= 4 else 60, 10, replace=False)]
    levels = pd.DataFrame((1 + r).cumprod(0), index=days, columns=names)
    market = pd.DataFrame({"market": r.mean(1), "rf": 0.0}, index=days)
    return levels, pd.DataFrame(rows), market


def test_real_skill_is_found_and_passes():
    f = follow.Follow(*_world(0.002), CFG)
    r = f.run()
    assert r["passed"] and r["beats_random"] == 1.0 and set(f.ciks[f.now]) <= {1, 2, 3, 4}
    w = f.persistence()
    by = {x["years"]: x for x in w["streaks"]}
    assert by[1]["real"] == pytest.approx(by[1]["luck"]) and by[3]["real"] > 1.5 * by[3]["luck"]
    assert w["fade"][0]["winners"] > w["fade"][0]["losers"] + 0.1


def test_no_skill_gives_no_streaks_beyond_luck():
    f = follow.Follow(*_world(0.0, filers=300), CFG)
    w = f.persistence()
    assert abs(w["fade"][0]["winners"] - w["fade"][0]["everyone"]) < 0.05
    assert w["streaks"][1]["real"] == pytest.approx(w["streaks"][1]["luck"], abs=0.03)


def test_choices_never_use_the_future():
    levels, books, market = _world(0.001)
    f = follow.Follow(levels, books, market, CFG)
    q = 12
    cut = f.start[q]
    after = levels.copy()
    after.iloc[cut + 1:] *= np.random.default_rng(5).uniform(0.2, 5, after.iloc[cut + 1:].shape)
    later = market.copy()
    later.iloc[cut + 1:] = 0.01
    g = follow.Follow(after, books[books["period"] <= f.periods[q]], later, CFG)
    for top, h, rule in f.cells():
        a, b = f.choose(q, top, h, rule), g.choose(q, top, h, rule)
        assert len(a) and list(f.ciks[a]) == list(g.ciks[b])


def test_costs_and_dead_stocks_by_hand():
    days = pd.bdate_range("2020-01-01", "2020-12-31")
    levels = pd.DataFrame({"A": 1.0, "B": 1.0}, index=days)
    p1, p2 = pd.Timestamp("2020-03-31"), pd.Timestamp("2020-06-30")
    books = pd.DataFrame([{"cik": 1, "manager": "X", "period": p, "cusip": c, "ticker": c, "small": c == "B"} for p, c in ((p1, "A"), (p2, "B"))])
    f = follow.Follow(levels, books, pd.DataFrame({"market": 0.0, "rf": 0.0}, index=days), {"cost_large": 0.001, "cost_small": 0.005})
    r = f.hold({0: np.array([0]), 1: np.array([0])})
    assert r[r != 0].round(6).tolist() == [-0.001, -0.006]  # buy A; then sell A and buy B
    assert r.index[0] > p1 + pd.Timedelta(days=45)
    levels.loc["2020-06-01":, "A"] = 1e-9  # a failed company
    f = follow.Follow(levels, books, pd.DataFrame({"market": 0.0, "rf": 0.0}, index=days))
    assert (1 + f.hold({0: np.array([0])})).prod() < 1e-6


def test_settings_tool_and_page(tmp_path):
    levels, books, market = _world(0.002)
    with pytest.raises(ValueError, match="unknown setting"):
        follow.Follow(levels, books, market, {"topz": [1]})
    home = SimpleNamespace(root=tmp_path / "home" / "quant", data_dir=tmp_path / "big")
    tool = {t.name: t for t in plugin.make_tools(home)}["holdings_13f_follow"]
    assert "rerun=True" in tool.invoke({}) and "no levels, books, market" in tool.invoke({"rerun": True})
    assert viewer.api("/api/factors/13f-follow", {}, tmp_path / "home", None) == (200, {"follow": None})
    d = folder(home.data_dir) / "follow"
    d.mkdir(parents=True)
    for n, t in (("levels", levels), ("books", books), ("market", market)):
        t.to_parquet(d / f"{n}.parquet")
    (d / "follow.toml").write_text("tops = [0.05, 0.2]\nhorizons = [4, 8]\ntrack = 4\nrandom_draws = 5\nmin_funds = 2\n")
    out = tool.invoke({"rerun": True})
    assert "PASSED" in out and "Next:" in out and tool.invoke({}) == out
    code, data = viewer.api("/api/factors/13f-follow", {}, tmp_path / "home", None)
    r = data["follow"]
    assert code == 200 and r["config"]["horizons"] == [4, 8] and sum(x["weight"] for x in r["portfolio"]["stocks"]) == pytest.approx(1)
