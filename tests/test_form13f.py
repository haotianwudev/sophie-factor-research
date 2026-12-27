"""Form 13F (sophie_factor_research.form13f): units, repeats, amendments, splits, the watchlist and the tools, offline.
Every firm and number here is made up."""

from __future__ import annotations

import json
import zipfile
from types import SimpleNamespace

import pandas as pd
import pytest

from sophie_factor_research import plugin, viewer
from sophie_factor_research.form13f import cusip, folder, load_firms, sync, watchlist
from sophie_factor_research.form13f.store import Store, fix_units, known_holdings

PRICE = {"AAA000001": 10.0, "BBB000002": 50.0, "CCC000003": 200.0, "G11111111": 5.0}
TICK = {"AAA000001": "AAA", "BBB000002": "BBB/A", "G11111111": "FRN"}
CROWD = range(101, 107)  # six fillers holding everything, so each stock has a median price


def _zip(path, filings):
    """filings: dicts cik, form, period, filed, rows [(cusip, shares, putcall)], optional amendment, scale, notice."""
    t = {"SUBMISSION": ["ACCESSION_NUMBER\tFILING_DATE\tSUBMISSIONTYPE\tCIK\tPERIODOFREPORT"],
         "COVERPAGE": ["ACCESSION_NUMBER\tAMENDMENTTYPE\tFILINGMANAGER_NAME"], "OTHERMANAGER": ["ACCESSION_NUMBER\tCIK\tNAME"],
         "INFOTABLE": ["ACCESSION_NUMBER\tNAMEOFISSUER\tTITLEOFCLASS\tCUSIP\tVALUE\tSSHPRNAMT\tSSHPRNAMTTYPE\tPUTCALL"]}
    d = lambda s: pd.Timestamp(s).strftime("%d-%b-%Y").upper()  # noqa: E731
    for i, f in enumerate(filings):
        acc = f.get("acc", f"{path.stem[:8]}-{i:03d}")
        t["SUBMISSION"].append(f"{acc}\t{d(f['filed'])}\t{f['form']}\t{f['cik']:010d}\t{d(f['period'])}")
        t["COVERPAGE"].append(f"{acc}\t{f.get('amendment', '')}\tManager {f['cik']}")
        if f.get("notice"):
            t["OTHERMANAGER"].append(f"{acc}\t{f['notice'][0]:010d}\t{f['notice'][1]}")
        for c, sh, pc in f.get("rows", []):
            p = f.get("prices", PRICE)[c]
            t["INFOTABLE"].append(f"{acc}\tIssuer {c[:3]}\t{'' if c[0] == 'G' else 'COM'}\t{c}\t{sh * p * f.get('scale', 1):.0f}\t{sh}\tSH\t{pc}")
    with zipfile.ZipFile(path, "w") as z:
        for name, lines in t.items():
            z.writestr(name + ".tsv", "\n".join(lines) + "\n")


def _crowd(period, filed, a_shares=1000, prices=PRICE):
    return [{"cik": c, "form": "13F-HR", "period": period, "filed": filed, "prices": prices,
             "rows": [("AAA000001", a_shares, ""), ("BBB000002", 200, ""), ("CCC000003", 50, ""), ("G11111111", 3000, "")]} for c in CROWD]


def _figi(jobs):
    out = []
    for j in jobs:
        c = j["idValue"]
        assert j["idType"] == ("ID_CINS" if c[0].isalpha() else "ID_CUSIP")
        out.append({"data": [{"exchCode": "GR", "ticker": "XX9", "name": "n", "securityType2": "Common Stock"},
                             {"exchCode": "US", "ticker": TICK[c], "name": "n", "securityType2": "Common Stock"}]}
                   if c in TICK else {"warning": "No identifier found."})
    return out


@pytest.fixture
def root(tmp_path):
    r = folder(tmp_path / "big")
    (r / "raw").mkdir(parents=True)
    (r / "firms.toml").write_text('[[firm]]\nname = "Small Fund"\ncik = 7\ngroup = "patient"\ntop = 2\n'
                                  '[[firm]]\nname = "Moved Fund"\ncik = 8\n[[firm]]\nname = "Quiet Fund"\ncik = 9\n'
                                  '[[firm]]\nname = "New Number"\ncik = 11\nformer = [10]\n'
                                  '[tickers]\n"CCC000003" = "ccc"\n', encoding="utf-8")
    q2, q3 = "2026-06-30", "2026-09-30"
    after = {**PRICE, "AAA000001": 5.0}  # AAA splits 2 for 1 between the quarters
    _zip(r / "raw" / "01jun2026-31aug2026_form13f.zip", _crowd(q2, "2026-08-14") + [
        {"cik": 7, "form": "13F-HR", "period": q2, "filed": "2026-08-14", "rows": [("AAA000001", 100, ""), ("BBB000002", 40, ""), ("G11111111", 100, "")]},
        {"cik": 8, "form": "13F-HR", "period": q2, "filed": "2026-08-14", "rows": [("BBB000002", 10, "")]},
        {"cik": 9, "form": "13F-HR", "period": q2, "filed": "2026-08-14", "rows": [("BBB000002", 10, "")]},
        {"cik": 10, "form": "13F-HR", "period": q2, "filed": "2026-08-14", "rows": [("CCC000003", 10, "")]}])
    _zip(r / "raw" / "01sep2026-30nov2026_form13f.zip", _crowd(q3, "2026-11-16", 2000, after) + [
        # still in thousands, BBB on two rows, and a put that must not count as a holding
        {"cik": 7, "form": "13F-HR", "period": q3, "filed": "2026-11-16", "scale": 0.001, "prices": after,
         "rows": [("AAA000001", 200_000, ""), ("BBB000002", 30_000, ""), ("BBB000002", 30_000, ""), ("CCC000003", 5_000, ""), ("AAA000001", 900_000, "Put")]},
        {"cik": 8, "form": "13F-NT", "period": q3, "filed": "2026-11-16", "notice": (77, "PARENT INC")},
        {"cik": 11, "form": "13F-HR", "period": q3, "filed": "2026-11-16", "prices": after, "rows": [("CCC000003", 10, ""), ("BBB000002", 4, "")]}])
    return r


def _sync(root, **kw):
    none = lambda cik: {"filings": {"recent": {"accessionNumber": [], "form": [], "filingDate": []}}}  # noqa: E731
    return sync.sync(root, **{"download": False, "workers": 1, "fetch_submissions": none, "fetch_figi": _figi, "log": lambda *_: None, **kw})


def test_store_fixes_units_and_sums_repeats(root):
    done = _sync(root)
    assert not done["errors"] and [p["units_fixed"] for p in done["parsed"]] == [0, 1]
    h = Store(root).read("holdings", [("cik", "in", [7])])
    now = h[h["period"] == "2026-09-30"].set_index(["cusip", "kind"])["value"]
    assert now["BBB000002", "stock"] == pytest.approx(60_000 * 50)  # two rows summed, thousands corrected
    assert now["AAA000001", "stock"] == pytest.approx(200_000 * 5) and now["AAA000001", "put"] == pytest.approx(900_000 * 5)
    assert _sync(root)["parsed"] == []  # a second run parses nothing again


def test_units_before_2023_are_thousands_and_an_early_dollar_filer_is_caught():
    rows = [{"accession": f"a{i}", "cik": i, "period": pd.Timestamp("2021-12-31"), "filed": pd.Timestamp("2022-02-14"),
             "cusip": "AAA000001", "kind": "stock", "shares": 1000.0, "value": 10.0 if i else 10_000.0} for i in range(8)]
    h, fixes = fix_units(pd.DataFrame(rows))
    assert h["value"].tolist() == pytest.approx([10_000.0] * 8) and fixes == {"a0": 0.001}


def test_amendments_count_only_from_their_own_date():
    f = pd.DataFrame([("o", "13F-HR", "2024-02-14", ""), ("n", "13F-HR/A", "2024-05-15", "NEW HOLDINGS"), ("r", "13F-HR/A", "2024-06-03", "RESTATEMENT")],
                     columns=["accession", "form", "filed", "amendment"]).assign(cik=1, period=pd.Timestamp("2023-12-31"))
    f["filed"] = pd.to_datetime(f["filed"])
    h = pd.DataFrame([("o", "X", 10.0), ("n", "SECRET", 5.0), ("r", "X", 12.0)], columns=["accession", "cusip", "shares"]).assign(kind="stock", value=1.0)
    at = lambda d: known_holdings(f, h, "2023-12-31", d)[0].set_index("cusip")["shares"].to_dict()  # noqa: E731
    assert at("2024-02-01") == {} and at("2024-03-01") == {"X": 10}
    assert at("2024-05-15") == {"X": 10, "SECRET": 5}  # the hidden position appears only now
    assert at("2024-07-01") == {"X": 12}  # a restatement replaces everything before it


def test_watchlist_reads_changes_splits_and_missing_filings(root):
    _sync(root)
    bars = lambda syms, start: pd.DataFrame([{"date": pd.Timestamp(d), "symbol": s, "adj_close": p}  # noqa: E731
                                             for s in syms for d, p in (("2026-09-30", 10.0), ("2026-12-01", 12.0))])
    w = watchlist.build(root, prices=bars)
    by = {r["name"]: r for r in w["firms"]}
    small = {m["cusip"]: m for m in by["Small Fund"]["positions"]}
    assert small["AAA000001"]["split"] == pytest.approx(2.0)
    assert small["AAA000001"]["change"] == pytest.approx(200_000 / 200 - 1)  # against the split-adjusted 200, not 100
    assert small["CCC000003"]["action"] == "new" and small["CCC000003"]["ticker"] == "CCC"  # named by hand in firms.toml
    assert small["G11111111"]["action"] == "sold" and small["G11111111"]["weight"] == 0
    assert small["BBB000002"]["ticker"] == "BBB-A" and small["BBB000002"]["since"] == pytest.approx(0.2)
    assert sum(m["weight"] for m in small.values()) == pytest.approx(1.0)
    assert by["Small Fund"]["options"][0]["kind"] == "put" and by["Small Fund"]["kept_1q"] == pytest.approx(3000 / 3500)
    assert by["Moved Fund"]["status"] == "moved" and "PARENT INC (77)" in by["Moved Fund"]["message"]
    assert by["Quiet Fund"]["status"] == "not filed" and "not a sale" in by["Quiet Fund"]["message"]
    moved = {m["ticker"]: m["action"] for m in by["New Number"]["positions"]}
    assert moved == {"CCC": "held", "BBB-A": "new"}  # last quarter came from the firm's old filer number
    assert {f["firm"] for s in w["shared"] if s["ticker"] == "BBB-A" for f in s["firms"]} == {"Small Fund", "New Number"}
    assert "Small Fund" in watchlist.to_text(w) and "| CCC Issuer CCC | new |" in watchlist.to_text(w, "small")


def test_a_real_purchase_by_everyone_is_not_a_split():
    b = pd.DataFrame({"cik": range(6), "cusip": "X", "shares": [100.0] * 6})
    n = b.assign(shares=[130.0, 180.0, 150.0, 260.0, 210.0, 400.0])
    assert watchlist.split_factors(b, n) == {}


def test_a_new_security_code_is_not_a_sale():
    book = lambda rows: pd.DataFrame(rows, columns=["key", "cusip", "shares", "value"]).set_index("key").assign(weight=0.5)  # noqa: E731
    old = book([("BRC111105", "BRC111105", 1000.0, 10.0), ("CLA", "XYZ222101", 10.0, 5.0), ("PFD333309", "PFD333309", 5.0, 5.0)])
    new = book([("BRCC", "BRC111204", 150.0, 15.0), ("CLB", "XYZ222200", 10.0, 5.0), ("PFDC", "PFD333101", 5.0, 5.0)])
    cls = {"PFD333309": "CV PFD SER B"}
    linked = watchlist.link_codes(old, new, {"XYZ222101": "CLA"}, cls)
    act = lambda splits: {r["key"]: (r["action"], r["change"]) for r in watchlist.compare(linked, new, splits)}  # noqa: E731
    assert act({})["BRCC"] == ("new code", None)  # ratio unknown: no invented trade
    assert act({"BRC111105": 0.1})["BRCC"] == ("added", pytest.approx(0.5))  # known 1-for-10: 100 -> 150
    assert act({})["CLA"][0] == "sold" and act({})["CLB"][0] == "new"  # two live share classes: a real switch
    assert act({})["PFD333309"][0] == "sold"  # a preferred share is not the common


def test_deadline_and_freeze(root):
    assert [f"{watchlist.deadline(p):%Y-%m-%d}" for p in ("2025-12-31", "2026-09-30", "2026-12-31", "2026-06-30")] == \
        ["2026-02-17", "2026-11-16", "2027-02-16", "2026-08-14"]
    _sync(root)
    w = watchlist.build(root)
    with pytest.raises(ValueError, match="deadline"):
        watchlist.freeze(root, w, today="2026-11-16")
    path = watchlist.freeze(root, w, today="2026-11-17")
    with pytest.raises(ValueError, match="never changed"):
        watchlist.freeze(root, w, today="2026-11-18")
    assert json.loads(path.read_text())["frozen"] == "2026-11-17"


def test_single_filing_matches_the_quarterly_file(root):
    """The same report read from EDGAR's XML and from the SEC's quarterly file gives the same holdings."""
    _sync(root)
    st = Store(root)
    ns = 'xmlns="http://www.sec.gov/edgar/thirteenffiler"'
    cover = f'<edgarSubmission {ns}><submissionType>13F-HR</submissionType><periodOfReport>09-30-2026</periodOfReport><filingManager><name>Manager 7</name></filingManager></edgarSubmission>'
    row = lambda c, v, s, x="": (f"<n:infoTable><n:nameOfIssuer>I</n:nameOfIssuer><n:titleOfClass>COM</n:titleOfClass><n:cusip>{c}</n:cusip><n:value>{v}</n:value>"  # noqa: E731
                                 f"<n:shrsOrPrnAmt><n:sshPrnamt>{s}</n:sshPrnamt><n:sshPrnamtType>SH</n:sshPrnamtType></n:shrsOrPrnAmt>{x}</n:infoTable>")
    table = ('<n:informationTable xmlns:n="http://www.sec.gov/edgar/document/thirteenf/informationtable">' + row("AAA000001", 1000, 200_000)
             + row("BBB000002", 1500, 30_000) * 2 + row("CCC000003", 1000, 5_000) + row("AAA000001", 4500, 900_000, "<n:putCall>Put</n:putCall>") + "</n:informationTable>")
    done = _sync(root, fetch_submissions=lambda c: {"filings": {"recent": {"accessionNumber": ["x-1"] if c == 7 else [], "form": ["13F-HR"], "filingDate": ["2026-11-16"]}}},
                 fetch_filing=lambda c, a: (cover.encode(), table.encode()))
    assert done["filings"] == [{"accession": "x-1", "period": "2026-09-30", "rows": 4, "units_fixed": 1}] and not done["errors"]
    h = st.read("holdings", [("cik", "in", [7]), ("period", "==", pd.Timestamp("2026-09-30"))])
    a, b = (g.set_index(["cusip", "kind"])[["shares", "value"]].sort_index() for _, g in h.groupby("accession"))
    pd.testing.assert_frame_equal(a, b)


def test_one_firm_failing_is_reported_not_fatal(root):
    def boom(cik):
        raise RuntimeError("HTTP 500")
    done = _sync(root, fetch_submissions=boom)
    assert len(done["errors"]) == 4 and len(done["parsed"]) == 2


def test_ticker_cache_asks_once_and_keeps_delisted_names(tmp_path):
    asked = []

    def fetch(jobs):
        asked.append(len(jobs))
        return [{"data": [{"exchCode": "UN", "ticker": "OLD", "name": "Gone Inc", "securityType2": "Common Stock"}]} for _ in jobs]
    assert cusip.update(tmp_path, ["1", "2", "3"], fetch=fetch, batch=2, log=lambda *_: None) == {"asked": 3, "cached": 3}
    assert cusip.update(tmp_path, ["1", "2", "3"], fetch=fetch, batch=2, log=lambda *_: None)["asked"] == 0 and asked == [2, 1]
    c = cusip.load(tmp_path)
    assert (c["ticker"] == "OLD").all() and not c["listed"].any()


def test_firm_list_errors_say_what_to_do(tmp_path):
    with pytest.raises(ValueError, match="no firm list yet"):
        load_firms(tmp_path)
    (tmp_path / "firms.toml").write_text('[[firm]]\nname = "X"\ncik = "12"\n')
    with pytest.raises(ValueError, match="numeric cik"):
        load_firms(tmp_path)


def test_tools_and_viewer(root, tmp_path):
    home = SimpleNamespace(root=tmp_path / "home" / "quant", data_dir=tmp_path / "big")
    tools = {t.name: t for t in plugin.make_tools(home)}
    assert "holdings_13f_sync" in plugin.ASK_BEFORE and "holdings_13f" not in plugin.ASK_BEFORE
    assert "no watchlist yet" in tools["holdings_13f"].invoke({}) and viewer.api("/api/factors/13f", {}, tmp_path / "home", None) == (200, {"watchlist": None})
    _sync(root)
    sync.publish(home, root)
    assert "Next:" in tools["holdings_13f"].invoke({}) and "## Small Fund" in tools["holdings_13f"].invoke({"firm": "small"})
    assert tools["holdings_13f"].invoke({"firm": "nobody"}).startswith("Error: no followed firm")
    assert "firms followed: 4" in tools["holdings_13f"].invoke({"status_only": True})
    code, data = viewer.api("/api/factors/13f", {}, tmp_path / "home", None)
    assert code == 200 and data["watchlist"]["period"] == "2026-09-30"
