"""Free external factor returns (Fama-French, AQR, JKP) as one daily dataset SOPHIE can read: `us_factors`.

The downloads stay where they are (SOPHIE_QUANT_DATA/external_factors, i.e. D:\\sophie-data\\external_factors,
see its README.md); `build` reads them and writes one wide Parquet next to them (one row per day, decimal returns),
and `register` adds it to SOPHIE's registry as a `series` dataset. Nothing here touches the network: refreshing the
downloads is a separate, manual step.

Columns (daily, decimal, US):
    Ken French   mkt_rf smb hml rmw cma rf (FF5 2x3) and mom      from 1963
    AQR          qmj bab (the USA column; self-financing)         QMJ from 1957, BAB from 1930 (openpyxl needed)
    JKP          jkp_<theme> for its 13 themes (capped value weight)  from 1926

The factor sets (which columns a model or an attribution uses) are in ls/worker/factors.py:FACTOR_SETS.

    python -m sophie_factor_research.external            # build + register
    python -m sophie_factor_research.external --status
"""

from __future__ import annotations

import json
from pathlib import Path

DATASET = "us_factors"
FILE = "us_factors_daily.parquet"
MANIFEST = "us_factors_manifest.json"
KF = {"ken_french/F-F_Research_Data_5_Factors_2x3_daily_CSV/F-F_Research_Data_5_Factors_2x3_daily.csv":
      {"Mkt-RF": "mkt_rf", "SMB": "smb", "HML": "hml", "RMW": "rmw", "CMA": "cma", "RF": "rf"},
      "ken_french/F-F_Momentum_Factor_daily_CSV/F-F_Momentum_Factor_daily.csv": {"Mom": "mom"}}
AQR = {"aqr/Quality-Minus-Junk-Factors-Daily.xlsx": ("QMJ Factors", "qmj"),
       "aqr/Betting-Against-Beta-Equity-Factors-Daily.xlsx": ("BAB Factors", "bab")}
JKP = "jkp/[usa]_[all_themes]_[daily]_[vw_cap]/[usa]_[all_themes]_[daily]_[vw_cap].csv"


def source_dir(home) -> Path:
    """Where the downloads are: external_factors in SOPHIE_QUANT_DATA (D:\\sophie-data\\external_factors), or beside it."""
    d = Path(home.data_dir)
    return next((p for p in (d / "external_factors", d.parent / "external_factors") if p.is_dir()), d / "external_factors")


def _ken_french(path: Path, names: dict):
    """A Ken French daily CSV: a text preamble, a header row starting with a comma, YYYYMMDD rows in percent, then
    a copyright line."""
    import pandas as pd

    lines = path.read_text(encoding="latin-1").splitlines()
    head = next(i for i, ln in enumerate(lines) if ln.startswith(",") or ln.strip().startswith(",Mom"))
    rows = [ln for ln in lines[head + 1:] if ln[:8].strip().isdigit() and len(ln.split(",")[0].strip()) == 8]
    cols = ["date"] + [c.strip() for c in lines[head].split(",")[1:]]
    df = pd.DataFrame([r.split(",") for r in rows], columns=cols)
    df["date"] = pd.to_datetime(df["date"].str.strip(), format="%Y%m%d")
    out = df.set_index("date")[list(names)].apply(pd.to_numeric, errors="coerce") / 100.0
    return out.rename(columns=names)


def _aqr(path: Path, sheet: str, name: str):
    """An AQR daily workbook's USA column (the header row is the one starting with DATE)."""
    import pandas as pd

    head = pd.read_excel(path, sheet_name=sheet, header=None, usecols="A", nrows=60)
    row = int(head.index[head.iloc[:, 0].astype(str).str.strip().eq("DATE")][0])
    df = pd.read_excel(path, sheet_name=sheet, header=row, usecols=lambda c: c in ("DATE", "USA"))
    df["DATE"] = pd.to_datetime(df["DATE"], format="%m/%d/%Y", errors="coerce")
    return df.dropna(subset=["DATE"]).set_index("DATE")["USA"].rename(name).astype(float)


def _jkp(path: Path):
    import pandas as pd

    df = pd.read_csv(path, usecols=["name", "date", "ret"])
    wide = df.pivot_table(index="date", columns="name", values="ret")
    wide.index = pd.to_datetime(wide.index)
    return wide.rename(columns=lambda c: f"jkp_{c}")


def build(src: Path, out_dir: Path | None = None, log=print) -> dict:
    """Read every source that is there, write FILE and MANIFEST into out_dir (default: src); returns the manifest
    (columns, each column's first and last day, sources, what was skipped and why)."""
    import pandas as pd

    src, parts, skipped = Path(src), [], {}
    out_dir = Path(out_dir or src)
    for rel, names in KF.items():
        p = src / rel
        if p.is_file():
            parts.append(_ken_french(p, names))
        else:
            skipped[rel] = "missing"
    for rel, (sheet, name) in AQR.items():
        p = src / rel
        if not p.is_file():
            skipped[rel] = "missing"
            continue
        try:
            parts.append(_aqr(p, sheet, name))
        except ImportError:
            skipped[rel] = "openpyxl is not installed (SOPHIE's docs extra has it)"
    if (src / JKP).is_file():
        parts.append(_jkp(src / JKP))
    else:
        skipped[JKP] = "missing"
    if not parts:
        raise FileNotFoundError(f"no factor files under {src} (see its README.md for what to download)")
    df = pd.concat(parts, axis=1, sort=True)
    df.index.name = "date"
    df = df.dropna(how="all")
    out_dir.mkdir(parents=True, exist_ok=True)
    df.reset_index().to_parquet(out_dir / FILE, index=False)
    spans = {c: [str(df[c].first_valid_index().date()), str(df[c].last_valid_index().date())] for c in df.columns}
    m = {"file": str(out_dir / FILE), "rows": int(len(df)), "columns": spans, "skipped": skipped,
         "units": "daily decimal returns", "sources": str(src / "README.md"),
         "built": pd.Timestamp.now().isoformat(timespec="seconds")}
    (out_dir / MANIFEST).write_text(json.dumps(m, indent=2))
    log(f"wrote {out_dir / FILE}: {len(df)} days, {len(df.columns)} columns")
    return m


def register(home, m: dict) -> str:
    """Register (or refresh) the built file as the `us_factors` series dataset."""
    from sophie_code.quant import datasets

    cols = m["columns"]
    last = {c: v[1] for c, v in cols.items()}
    about = ("Free US factor returns, daily decimal: Fama-French 5 (mkt_rf smb hml rmw cma, rf) + mom (Ken French, "
             f"to {last.get('mkt_rf')}), AQR qmj bab (to {last.get('qmj')}), JKP themes jkp_* (to "
             f"{last.get('jkp_value')}). Factor sets: capm, ff3, ff5_mom, aqr, jkp_themes (qlib_ls attribution and "
             "risk models).")
    datasets.add(home, DATASET, m["file"], "series", description=about, status=str(Path(m["file"]).parent / MANIFEST))
    return DATASET


def status(home) -> str:
    p = source_dir(home) / MANIFEST
    if not p.is_file():
        return f"No {DATASET} yet. Next: factor_data_sync builds it from {source_dir(home)}."
    m = json.loads(p.read_text())
    lines = [f"{DATASET}: {m['rows']} days, built {m['built']} from {m['sources']}"]
    lines += [f"- {c}: {a} to {b}" for c, (a, b) in m["columns"].items()]
    if m.get("skipped"):
        lines.append("skipped: " + "; ".join(f"{k} ({v})" for k, v in m["skipped"].items()))
    return "\n".join(lines)


def main() -> int:
    import argparse
    import sys

    from sophie_code.config import Settings, init_home
    from sophie_code.quant.home import QuantHome

    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args()
    init_home(Settings().home)  # loads SOPHIE's .env into the environment
    home = QuantHome.from_settings(Settings())
    if a.status:
        print(status(home))
        return 0
    m = build(source_dir(home))
    print(f"registered dataset {register(home, m)}")
    print(status(home))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
