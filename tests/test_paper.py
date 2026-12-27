"""The paper record of copied 13F filers (form13f.paper), offline with made-up filers and prices."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from sophie_factor_research import plugin
from sophie_factor_research.form13f import folder, paper

NY = "America/New_York"
DAYS = pd.bdate_range("2026-12-21", "2028-03-31")
PX = {"AAA": 10.0, "BBB": 20.0, "CCC": 40.0, "WRONG": 6.6, "FUND": 30.0, "SPY": 500.0, "BIL": 90.0}
CODES = {"AAA000001": "AAA", "BBB000002": "BBB", "CCC000003": "CCC", "DDD000004": "WRONG", "EEE000005": "", "FFF000006": "FUND"}
TOML = 'first = "2026-12-31"\ntop = 2\ncost = 0.01\n[[manager]]\nname = "One"\ncik = 1\ngroup = "chosen"\n[[manager]]\nname = "Two"\ncik = 2\ngroup = "random"\n'


def _filing(period, rows):
    cover = (f"<edgarSubmission><submissionType>13F-HR</submissionType><filingManager><name>M</name></filingManager>"
             f"<periodOfReport>{pd.Timestamp(period):%m-%d-%Y}</periodOfReport></edgarSubmission>").encode()
    table = "".join(f"<infoTable><nameOfIssuer>{c[:3]}</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>{c}</cusip><value>{sh * p:.0f}</value>"
                    f"<sshPrnamt>{sh}</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></infoTable>" for c, sh, p in rows)
    return cover, f"<informationTable>{table}</informationTable>".encode()


class World:
    """SEC, OpenFIGI and Yahoo in one: filings by cik as (accession, filed, period, rows), prices that can move or stop."""

    def __init__(self):
        self.filings, self.moves, self.gone = {1: [], 2: []}, {}, set()

    def fetch_submissions(self, cik):
        f = self.filings[cik]
        return {"filings": {"recent": {"accessionNumber": [x[0] for x in f], "form": ["13F-HR"] * len(f), "filingDate": [x[1] for x in f]}}}

    def fetch_filing(self, cik, acc):
        return _filing(*next((x[2], x[3]) for x in self.filings[cik] if x[0] == acc))

    def fetch_figi(self, jobs):
        t = [CODES[j["idValue"]] for j in jobs]
        return [{"data": [{"exchCode": "US", "ticker": x, "name": x, "securityType2": "Mutual Fund" if x == "FUND" else "Common Stock"}]} if x else {"warning": "none"} for x in t]

    def fetch_prices(self, symbols, start):
        rows = []
        for s in symbols:
            if s in self.gone:
                continue
            v = np.full(len(DAYS), PX[s])
            for day, factor in self.moves.get(s, []):
                v[DAYS >= day] *= factor
            rows.append(pd.DataFrame({"date": DAYS, "symbol": s, "close": v, "adj_close": v}))
        d = pd.concat(rows)
        return d[(d["date"] >= start) & (d["date"] <= self.today)]

    def go(self, root, now):
        self.today = pd.Timestamp(now)
        return paper.update(root, pd.Timestamp(now, tz=NY), log=lambda *_: None, fetch_prices=self.fetch_prices,
                            fetch_submissions=self.fetch_submissions, fetch_filing=self.fetch_filing, fetch_figi=self.fetch_figi)


@pytest.fixture
def setup(tmp_path):
    root, w = folder(tmp_path), World()
    paper.folder(root).mkdir(parents=True)
    (paper.folder(root) / "paper.toml").write_text(TOML, encoding="utf-8")
    w.filings[1] = [("1-1", "2027-02-10", "2026-12-31", [("DDD000004", 900, 50.0), ("EEE000005", 500, 50.0), ("FFF000006", 800, 30.0), ("AAA000001", 1000, 10.0), ("BBB000002", 400, 20.0), ("CCC000003", 10, 40.0)])]
    w.filings[2] = [("2-1", "2027-02-12", "2026-12-31", [("CCC000003", 100, 40.0)])]
    return root, w


def test_only_after_the_deadline_and_never_changed(setup):
    root, w = setup
    r = w.go(root, "2027-02-16 20:00")  # the deadline itself: a filer may still file
    assert not r["new"] and "Nothing recorded yet" in paper.to_text(r) and "2027-02-17" in paper.to_text(r)
    r = w.go(root, "2027-02-17 09:00")
    assert r["new"] == ["One", "Two"] and not r["errors"]
    b = paper.books(root, 1)[0]
    assert [s["ticker"] for s in b["stocks"]] == ["AAA", "BBB"]  # a wrong or missing ticker and a fund are passed over, by name
    assert [(s["name"], s["why"]) for s in b["passed_over"]] == [("DDD", "ticker trades at another price"), ("EEE", "no US ticker"), ("FFF", "a fund or partnership")]
    w.filings[1].append(("1-2", "2027-02-20", "2026-12-31", [("CCC000003", 100, 40.0)]))  # a later restatement
    assert not w.go(root, "2027-02-22 09:00")["new"] and paper.books(root, 1)[0] == b


def test_bought_at_the_first_close_after_recording(setup):
    root, w = setup
    w.moves = {"AAA": [("2027-02-17", 2.0), ("2027-02-18", 1.5), ("2027-02-19", 1.2)]}  # +100%, +50%, +20%
    w.go(root, "2027-02-17 17:00")  # after the close: the +50% of the next day is before our purchase
    one = w.go(root, "2027-02-19 17:00")["lines"][0]
    assert one["days"] == 1 and one["gain"] == pytest.approx(0.5 * 0.2 - 0.01)  # half the money in AAA, 1% cost
    assert one["sharpe"] is None and one["benchmark_gain"] == 0


def test_the_next_book_a_missed_quarter_and_a_stock_that_disappears(setup):
    root, w = setup
    w.go(root, "2027-02-17 09:00")
    w.filings[1].append(("1-3", "2027-05-12", "2027-03-31", [("CCC000003", 100, 40.0)]))
    w.moves = {"AAA": [("2027-03-01", 1.5)], "CCC": [("2027-08-20", 2.0)]}
    r = w.go(root, "2027-05-18 09:00")  # One is recorded, Two has not filed: it keeps the old book
    assert r["new"] == ["One"] and "Two has not filed" in r["errors"][0] and len(paper.books(root, 2)) == 1
    w.gone = {"AAA"}  # Yahoo drops a stock we once held: its stored prices stay
    r = w.go(root, "2027-06-30 17:00")
    # bought 1/2 AAA, 1/2 BBB (cost 1%); AAA +50%; then all sold and put into CCC (cost 2%)
    assert r["lines"][0]["gain"] == pytest.approx(1.25 * 0.99 * 0.98 - 1, abs=0.003)
    w.filings[1] += [("1-4", "2027-08-10", "2027-06-30", [("AAA000001", 1, 10.0)]), ("1-5", "2027-11-10", "2027-09-30", [("CCC000003", 100, 80.0)])]
    w.go(root, "2027-11-17 09:00")  # June was missed: never filled in later
    assert [b["period"] for b in paper.books(root, 1)] == ["2026-12-31", "2027-03-31", "2027-09-30"]
    two = w.go(root, "2028-03-20 17:00")["lines"][1]
    assert two["days"] > 252 and two["sharpe"] is not None and two["gain"] == pytest.approx(2 * 0.99 - 1)


def test_settings_and_tool(setup, tmp_path, monkeypatch):
    root, w = setup
    f = paper.folder(root) / "paper.toml"
    for bad, msg in ((TOML.replace("top = 2", "tpo = 2"), "unknown setting"), (TOML.replace("cik = 2", "cik = 1"), "its own numeric cik"), ("top = 2", "needs first")):
        f.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError, match=msg):
            paper.load(root)
    home = SimpleNamespace(root=tmp_path / "home", data_dir=tmp_path)
    tool = {t.name: t for t in plugin.make_tools(home)}["holdings_13f_paper"]
    f.unlink()
    assert "Create it like this" in tool.invoke({}) and "Next:" in tool.invoke({})
    f.write_text(TOML, encoding="utf-8")
    monkeypatch.setattr(paper, "update", lambda root: {**paper.result(root, paper.load(root), pd.DataFrame(), pd.Timestamp("2026-12-28")), "new": [], "errors": []})
    assert "Nothing recorded yet" in tool.invoke({}) and "2027-02-17" in tool.invoke({})
