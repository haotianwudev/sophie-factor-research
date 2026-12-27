"""13F filings as tables: parse the SEC's quarterly files and single EDGAR filings into the same rows, fix the
units, and answer "what was known about this filer's holdings on that day".

Three rules the data forces:
- Units. Values were in thousands before 2023-01-03 and are in dollars since, but a few percent of filers still use
  thousands. Each filing's prices (value / shares) are compared with the median over all filers.
- Repeats. One stock can take several rows of a filing (by co-manager or voting power): they are summed.
- Amendments. A restatement replaces the filing, "new holdings" adds to it, and either counts only from its own
  filing date: what was hidden at the time stays hidden in the past.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

import pandas as pd

DOLLARS_FROM = pd.Timestamp("2023-01-03")
MIN_HOLDERS = 5  # a median price needs this many filers
FILINGS = ["accession", "cik", "manager", "form", "period", "filed", "amendment", "reported_by"]
HOLDINGS = ["accession", "cik", "period", "filed", "cusip", "kind", "shares", "value"]


def _date(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s.str.title(), format="%d-%b-%Y", errors="coerce")


def _tidy(rows: pd.DataFrame) -> pd.DataFrame:
    """accession, cusip, kind, shares, value from raw rows (cusip, putcall, unit, shares, value), repeats summed."""
    cusip = rows["cusip"].astype(str).str.strip().str.upper().str.zfill(9)
    kind = rows["putcall"].astype("string").str.strip().str.lower()
    kind = kind.where(kind.isin(["put", "call"]), "stock").fillna("stock")
    bond = rows["unit"].astype("string").str.upper().eq("PRN").fillna(False) & kind.eq("stock")
    out = pd.DataFrame({"accession": rows["accession"], "cusip": cusip, "kind": kind.mask(bond, "bond").astype(str),
                        "shares": pd.to_numeric(rows["shares"], errors="coerce").fillna(0.0).astype(float),
                        "value": pd.to_numeric(rows["value"], errors="coerce").fillna(0.0).astype(float)})
    return out.groupby(["accession", "cusip", "kind"], as_index=False)[["shares", "value"]].sum()


def median_prices(holdings: pd.DataFrame) -> pd.DataFrame:
    """cusip, price, holders: the median value per share over the filers that hold it as stock."""
    h = holdings[(holdings["kind"] == "stock") & (holdings["shares"] > 0) & (holdings["value"] > 0)]
    p = (h["value"] / h["shares"]).groupby(h["cusip"]).agg(price="median", holders="size").reset_index()
    return p[p["holders"] >= MIN_HOLDERS].reset_index(drop=True)


def fix_units(holdings: pd.DataFrame, prices: pd.DataFrame | None = None) -> tuple[pd.DataFrame, dict[str, float]]:
    """Dollars everywhere. (rows, {accession: factor applied beyond the date rule}). prices: the reference, when the
    rows are too few to be their own (one filing)."""
    h = holdings.copy()
    h.loc[h["filed"] < DOLLARS_FROM, "value"] *= 1000.0
    ref = median_prices(h) if prices is None else prices
    s = h[(h["kind"] == "stock") & (h["shares"] > 0) & (h["value"] > 0)].merge(ref[["cusip", "price"]], on="cusip")
    ratio = (s["value"] / s["shares"] / s["price"]).groupby(s["accession"]).median()
    factor = pd.Series(1.0, index=ratio.index).mask(ratio.between(0.0003, 0.003), 1000.0).mask(ratio.between(300, 3000), 0.001)
    fixes = factor[factor != 1.0].to_dict()
    if fixes:
        h["value"] *= h["accession"].map(fixes).fillna(1.0)
    return h, fixes


def parse_data_set(path: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(filings, holdings, names) of one quarterly ZIP, units not yet fixed."""
    with zipfile.ZipFile(path) as z:
        member = {Path(n).stem.upper(): n for n in z.namelist()}

        def table(name: str, cols: list[str]) -> pd.DataFrame:
            with z.open(member[name]) as f:
                return pd.read_csv(f, sep="\t", dtype=str, quoting=3, usecols=cols)

        sub = table("SUBMISSION", ["ACCESSION_NUMBER", "FILING_DATE", "SUBMISSIONTYPE", "CIK", "PERIODOFREPORT"])
        cov = table("COVERPAGE", ["ACCESSION_NUMBER", "AMENDMENTTYPE", "FILINGMANAGER_NAME"])
        oth = table("OTHERMANAGER", ["ACCESSION_NUMBER", "CIK", "NAME"])
        info = table("INFOTABLE", ["ACCESSION_NUMBER", "NAMEOFISSUER", "TITLEOFCLASS", "CUSIP", "VALUE", "SSHPRNAMT",
                                   "SSHPRNAMTTYPE", "PUTCALL"])
    oth["who"] = oth["NAME"].fillna("") + " (" + oth["CIK"].fillna("?").str.lstrip("0") + ")"
    f = sub.merge(cov, on="ACCESSION_NUMBER", how="left").merge(
        oth.groupby("ACCESSION_NUMBER")["who"].agg("; ".join).rename("reported_by"), on="ACCESSION_NUMBER", how="left")
    filings = pd.DataFrame({"accession": f["ACCESSION_NUMBER"], "cik": f["CIK"].astype("int64"),
                            "manager": f["FILINGMANAGER_NAME"].fillna("").str.strip(), "form": f["SUBMISSIONTYPE"],
                            "period": _date(f["PERIODOFREPORT"]), "filed": _date(f["FILING_DATE"]),
                            "amendment": f["AMENDMENTTYPE"].fillna("").str.upper(),
                            "reported_by": f["reported_by"].where(f["SUBMISSIONTYPE"].str.startswith("13F-NT")).fillna("")})
    info = info.rename(columns={"ACCESSION_NUMBER": "accession", "CUSIP": "cusip", "PUTCALL": "putcall", "VALUE": "value",
                                "SSHPRNAMTTYPE": "unit", "SSHPRNAMT": "shares"})
    h = _tidy(info).merge(filings[["accession", "cik", "period", "filed"]], on="accession")
    names = pd.DataFrame({"cusip": info["cusip"].astype(str).str.strip().str.upper().str.zfill(9),
                          "name": info["NAMEOFISSUER"].str.strip(), "cls": info["TITLEOFCLASS"].str.strip()})
    return filings[FILINGS], h[HOLDINGS], names.drop_duplicates("cusip").reset_index(drop=True)


def _xml(raw: bytes):
    """The document with namespaces dropped (filers use different prefixes)."""
    root = ElementTree.fromstring(raw)
    for el in root.iter():
        el.tag = str(el.tag).rsplit("}", 1)[-1]
    return root


def parse_filing(cik: int, accession: str, filed: str, cover: bytes, table: bytes | None):
    """One EDGAR filing as the same three tables."""
    c = _xml(cover)
    text = lambda el, tag: (el.findtext(f".//{tag}") or "").strip()  # noqa: E731
    form = text(c, "submissionType")
    who = "; ".join(f"{text(m, 'name')} ({text(m, 'cik').lstrip('0') or '?'})" for m in c.iter("otherManager"))
    period = pd.to_datetime(text(c, "periodOfReport") or text(c, "reportCalendarOrQuarter"), format="%m-%d-%Y")
    manager = c.find(".//filingManager")
    filings = pd.DataFrame([{"accession": accession, "cik": int(cik), "manager": text(manager, "name") if manager is not None else "",
                             "form": form, "period": period, "filed": pd.Timestamp(filed),
                             "amendment": text(c, "amendmentType").upper(),
                             "reported_by": who if form.startswith("13F-NT") else ""}], columns=FILINGS)
    rows = [{"accession": accession, "name": text(e, "nameOfIssuer"), "cls": text(e, "titleOfClass"), "cusip": text(e, "cusip"),
             "value": text(e, "value"), "shares": text(e, "sshPrnamt"), "unit": text(e, "sshPrnamtType"),
             "putcall": text(e, "putCall")} for e in (_xml(table).iter("infoTable") if table else [])]
    if not rows:
        return filings, pd.DataFrame(columns=HOLDINGS), pd.DataFrame(columns=["cusip", "name", "cls"])
    raw = pd.DataFrame(rows)
    h = _tidy(raw).merge(filings[["accession", "cik", "period", "filed"]], on="accession")
    raw["cusip"] = raw["cusip"].str.upper().str.zfill(9)
    return filings, h[HOLDINGS], raw[["cusip", "name", "cls"]].drop_duplicates("cusip").reset_index(drop=True)


class Store:
    """The parsed files under <root>/store. Reads are filtered by filer, so a watchlist never loads a whole quarter."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.dir = self.root / "store"

    def stems(self) -> list[str]:
        return sorted(p.name[: -len("_filings.parquet")] for p in self.dir.glob("*_filings.parquet"))

    def write(self, stem: str, filings, holdings, names, prices=None) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tables = {"names": names, "holdings": holdings.sort_values(["cik", "accession"]), "filings": filings}
        if prices is not None:
            tables = {"prices": prices, **tables}
        for kind, df in tables.items():  # filings last: its presence means the set is complete
            tmp = self.dir / f"{stem}_{kind}.tmp"
            df.to_parquet(tmp, index=False, compression="zstd", row_group_size=100_000)
            tmp.replace(self.dir / f"{stem}_{kind}.parquet")

    def drop(self, stem: str) -> None:
        for p in self.dir.glob(f"{stem}_*.parquet"):
            p.unlink()

    def read(self, kind: str, filters=None, stems: list[str] | None = None) -> pd.DataFrame:
        files = [self.dir / f"{s}_{kind}.parquet" for s in (stems or self.stems())]
        parts = [pd.read_parquet(p, filters=filters) for p in files if p.is_file()]
        parts = [p for p in parts if len(p)] or parts[:1]
        return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()

    def add_data_set(self, path: Path) -> dict:
        """Parse one quarterly ZIP; its prices come from its own filers, per quarter reported."""
        filings, h, names = parse_data_set(path)
        main = h.loc[h["accession"].isin(filings["accession"]), "period"].mode().iloc[0]
        h, fixes = fix_units(h)
        stem = re.sub(r"[^0-9a-z\-]", "", path.stem.replace("_form13f", "").lower())
        prices = median_prices(h[h["period"] == main]).assign(period=main)
        self.write(stem, filings, h, names, prices)
        for s in [s for s in self.stems() if s.startswith("edgar_")]:  # the quarterly file now has these filings
            old = pd.read_parquet(self.dir / f"{s}_filings.parquet")
            if set(old["accession"]) <= set(filings["accession"]):
                self.drop(s)
        return {"file": stem, "period": f"{main:%Y-%m-%d}", "filings": len(filings), "rows": len(h), "units_fixed": len(fixes)}

    def prices(self, period=None) -> pd.DataFrame:
        """Median prices of one quarter (default: the newest stored)."""
        p = self.read("prices")
        if not len(p):
            return pd.DataFrame(columns=["cusip", "price", "holders", "period"])
        want = pd.Timestamp(period) if period is not None else p["period"].max()
        return p[p["period"] == want].drop_duplicates("cusip").reset_index(drop=True)

    def add_filing(self, cik: int, accession: str, filed: str, cover: bytes, table: bytes | None) -> dict:
        filings, h, names = parse_filing(cik, accession, filed, cover, table)
        fixes = {}
        if len(h):  # the last quarter's prices are close enough to tell a factor of 1,000
            h, fixes = fix_units(h, self.prices())
        self.write("edgar_" + accession.replace("-", ""), filings, h, names)
        return {"accession": accession, "period": f"{filings['period'].iloc[0]:%Y-%m-%d}", "rows": len(h), "units_fixed": len(fixes)}


def known_holdings(filings: pd.DataFrame, holdings: pd.DataFrame, period, asof=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(rows, the filings they come from) of ONE filer for one quarter as known on `asof` (default: now): the last full
    report (original or restatement) plus every "new holdings" amendment filed after it."""
    f = filings[(filings["period"] == pd.Timestamp(period)) & filings["form"].str.startswith("13F-HR")]
    if asof is not None:
        f = f[f["filed"] <= pd.Timestamp(asof)]
    f = f.drop_duplicates("accession").sort_values(["filed", "accession"])
    extra = f["form"].eq("13F-HR/A") & f["amendment"].eq("NEW HOLDINGS")
    full = f[~extra]
    if not len(full):
        return holdings.iloc[0:0], full
    base = full.iloc[-1]
    used = pd.concat([full.iloc[[-1]], f[extra & (f["filed"] >= base["filed"])]])
    h = holdings[holdings["accession"].isin(used["accession"])].drop_duplicates(["accession", "cusip", "kind"])
    return h.groupby(["cusip", "kind"], as_index=False)[["shares", "value"]].sum(), used
