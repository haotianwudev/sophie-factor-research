"""The A shares tab (ashares.py) on a small made-up data folder: no network, nothing of the user's."""

import json

import numpy as np
import pandas as pd
import pytest

from sophie_factor_research import ashares


@pytest.fixture
def data(tmp_path, monkeypatch):
    d = tmp_path / "data"
    ts = d / "cn_tushare"
    ts.mkdir(parents=True)
    monkeypatch.setenv("SOPHIE_QUANT_DATA", str(d))
    ashares._CACHE.clear()
    pd.DataFrame({"ts_code": ["600519.SH", "000001.SZ"], "symbol": ["600519", "000001"], "name": ["贵州茅台", "平安银行"],
                  "industry": ["白酒", "银行"], "list_status": ["L", "L"], "list_date": ["20010827", "19910403"], "delist_date": [None, None]}
                 ).to_parquet(ts / "stock_basic.parquet")
    pd.DataFrame({"ts_code": ["600519.SH"], "l1_name": ["食品饮料"], "l2_name": ["白酒Ⅱ"], "l3_name": ["白酒Ⅲ"], "in_date": ["20010731"],
                  "out_date": [np.nan]}).to_parquet(ts / "sw_members.parquet")
    pd.DataFrame({"index_code": ["000300.SH"] * 2, "con_code": ["600519.SH"] * 2, "trade_date": ["20050429", "20261231"], "weight": [1.0, 5.0]}
                 ).to_parquet(ts / "index_weight.parquet")
    pd.DataFrame({"ts_code": ["600519.SH", "600519.SH"], "name": ["G茅台", "贵州茅台"], "start_date": ["20060524", "20061013"], "end_date": ["20061012", None],
                  "change_reason": ["股改", "完成股改"]}).to_parquet(ts / "namechange.parquet")
    (ts / "cyq_perf").mkdir()
    for day, w in (("20261230", 88.0), ("20261231", 100.4)):   # 100.4: above its bound, shown as 100
        pd.DataFrame({"ts_code": ["600519.SH", "000001.SZ"], "trade_date": [day] * 2, "winner_rate": [w, 10.0], "weight_avg": [1394.8, 11.0],
                      "cost_5pct": [1170.0, 9.0], "cost_50pct": [1400.0, 11.0], "cost_95pct": [1867.5, 13.0]}).to_parquet(ts / "cyq_perf" / f"{day}.parquet")
    (ts / "income_vip").mkdir()
    pd.DataFrame({"ts_code": ["600519.SH"] * 2, "end_date": ["20260930"] * 2, "f_ann_date": ["20261031", "20270301"], "ann_date": ["20261031", "20270301"],
                  "report_type": ["1", "1"], "update_flag": ["0", "1"], "total_revenue": [1.33e11, 9e11], "n_income_attr_p": [6.4e10, 9e11]}
                 ).to_parquet(ts / "income_vip" / "20260930.parquet")
    f = d / "cn_factors" / "zoo_v1_ts"
    f.mkdir(parents=True)
    fams = {"Value": ["book_yield"], "Size": ["small"]}
    (f / "catalogue.json").write_text(json.dumps({"version": "zoo-v1-ts", "families": fams, "rules": {"rank": "r", "family": "f", "All": "a", "trouble": "t"},
        "factors": [{"name": "book_yield", "family": "Value", "formula": "1 / PB", "source": "Fama and French 1992", "data": "daily_basic pb", "known": "close"},
                    {"name": "small", "family": "Size", "formula": "minus log size", "source": "Banz 1981", "data": "daily_basic", "known": "close"}]}), encoding="utf-8")
    (f / "meta.json").write_text(json.dumps({"last": "2026-12-31", "coverage_of_safe_members": {"book_yield": 1.0, "small": 0.9}}), encoding="utf-8")
    me = pd.to_datetime(["2026-11-30", "2026-12-31"])
    rows = [{"month_end": m, "ts_code": c, "safe": True, "book_yield": b, "small": s, "family_value": fv, "All": a}
            for m in me for c, b, s, fv, a in (("600519.SH", 0.1, -28.0, 0.2, 0.5), ("000001.SZ", 1.5, -25.0, 0.9, 0.7), ("600000.SH", 0.8, -26.0, 0.6, 0.6))]
    pd.DataFrame(rows).to_parquet(f / "values.parquet")
    zoo = tmp_path / "zoo_table.json"
    zoo.write_text(json.dumps({"book_yield": {"lead": 0.032, "t": 1.6, "lead17": 0.014, "t17": 0.5, "passes": False}, "Value": {"lead": 0.048, "t": 2.6},
                               "All": {"lead": 0.077, "t": 4.9, "lead17": 0.038, "t17": 1.6}}), encoding="utf-8")
    monkeypatch.setenv("CN_ZOO_TABLE", str(zoo))
    return d


def test_the_library_joins_catalogue_results_coverage_and_sources(data, tmp_path):
    code, lib = ashares.api("/api/ashares/library", {}, tmp_path, None)
    assert code == 200 and [f["name"] for f in lib["factors"]] == ["book_yield", "small"]
    by = {f["name"]: f for f in lib["factors"]}
    assert by["book_yield"]["zoo"]["lead"] == 0.032 and by["small"]["zoo"] is None and by["small"]["coverage"] == 0.9
    assert lib["mix"]["t"] == 4.9 and lib["zoo_found"] and lib["built"]
    src = {s["folder"]: s for s in lib["sources"]}
    assert src["cyq_perf"]["files"] == 2 and src["stk_factor_pro"]["files"] == 0 and "estimate" in src["cyq_perf"]["holds"]
    assert "NaN" not in json.dumps(lib)


def test_a_stock_by_name_and_its_page(data, tmp_path):
    assert ashares.api("/api/ashares/search", {"q": ["茅台"]}, tmp_path, None)[1]["found"][0]["code"] == "600519.SH"
    assert ashares.api("/api/ashares/search", {"q": ["000001"]}, tmp_path, None)[1]["found"][0]["name"] == "平安银行"
    code, s = ashares.api("/api/ashares/stock", {"code": ["600519.sh"]}, tmp_path, None)
    assert code == 200 and s["who"]["name"] == "贵州茅台" and s["who"]["delist_date"] == ""
    assert s["sectors"][0]["out_date"] is None and s["member"] == [{"index": "CSI 300", "first": "20050429", "last": "20261231", "lists": 2}]
    assert [n["name"] for n in s["names"]] == ["G茅台", "贵州茅台"] and s["values_from"].startswith("the Tushare build")
    latest = {f["name"]: f for f in s["latest"]}
    assert latest["book_yield"]["rank"] == pytest.approx(1 / 3) and latest["small"]["family"] == "Size"
    assert s["monthly"][-1]["month_end"] == "2026-12-31" and s["monthly"][-1]["All"] == pytest.approx(1 / 3)
    assert [c["date"] for c in s["cyq"]] == ["2026-12-30", "2026-12-31"] and s["cyq"][-1]["winner_rate"] == 100.0   # clamped
    assert s["reports"] == [{"quarter": "20260930", "published": "20261031", "revenue": 1.33e11, "profit": 6.4e10}]   # as first published
    assert "NaN" not in json.dumps(s)


def test_without_the_tushare_build_the_zoo_values_are_used(data, tmp_path):
    (data / "cn_factors" / "zoo_v1_ts" / "values.parquet").unlink()
    z = data / "cn_zoo" / "final"
    z.mkdir(parents=True)
    pd.DataFrame({"book_yield": [0.1, 0.5], "Value": [0.3, 0.8], "All": [0.4, 0.6]},
                 index=pd.MultiIndex.from_tuples([(pd.Timestamp("2025-11-28"), "SH600519"), (pd.Timestamp("2025-11-28"), "SZ000001")])).to_parquet(z / "zoo_values.parquet")
    s = ashares.api("/api/ashares/stock", {"code": ["600519.SH"]}, tmp_path, None)[1]
    assert s["values_from"].startswith("the zoo's own") and s["monthly"][0]["Value"] == pytest.approx(0.5)


def test_bad_input_and_no_data(tmp_path, monkeypatch):
    monkeypatch.setenv("SOPHIE_QUANT_DATA", str(tmp_path / "nothing"))
    ashares._CACHE.clear()
    assert ashares.api("/api/ashares/stock", {"code": ["moutai"]}, tmp_path, None)[0] == 400
    assert ashares.api("/api/ashares/search", {"q": ["x"]}, tmp_path, None)[1] == {"found": []}
    lib = ashares.api("/api/ashares/library", {}, tmp_path, None)[1]
    assert lib["catalogue"] is None and not lib["built"]
    assert ashares.api("/api/ashares/nothing", {}, tmp_path, None)[0] == 404


def test_the_tab_is_registered(tmp_path):
    from sophie_code.extensions.viewer import tab_html

    t = ashares.tab()
    assert t.path == "/ashares" and t.shared_header and tab_html(t.name, t.body(), active=t.path).count("<header>") == 1
