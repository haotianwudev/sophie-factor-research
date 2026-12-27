"""Every network call of the 13F part, each a small function the callers take as a parameter (tests pass fakes)."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

from ..panel.sources import SEC_PAUSE, SourceError, _get, sec_headers

SEC = "https://www.sec.gov"
DATA_SETS_URL = SEC + "/data-research/sec-markets-data/form-13f-data-sets"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
FIGI_URL = "https://api.openfigi.com/v3/mapping"


def list_data_sets() -> list[str]:
    """URLs of the quarterly ZIPs, newest first, as the SEC's page lists them (it moves files between folders,
    so the links are read, never built)."""
    links = re.findall(r'href="([^"]*form13f\.zip)"', _get(DATA_SETS_URL, headers=sec_headers()).text)
    if not links:
        raise SourceError(f"{DATA_SETS_URL} lists no 13F files any more")
    urls = [u if u.startswith("http") else SEC + u for u in links]
    bad = [u for u in urls if not u.startswith(SEC + "/")]
    if bad:  # the contact in the User-Agent goes to the SEC only
        raise SourceError(f"unexpected link on the SEC's page: {bad[0]}")
    return list(dict.fromkeys(urls))


def download(url: str, target: Path) -> Path:
    """Stream to a temporary name, then rename: an interrupted download never looks complete."""
    import requests

    part = target.with_suffix(".part")
    with requests.get(url, headers=sec_headers(), stream=True, timeout=120, allow_redirects=False) as r:
        if r.status_code != 200:
            raise SourceError(f"{url}: HTTP {r.status_code}")
        with open(part, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    part.replace(target)
    return target


def fetch_submissions(cik: int) -> dict:
    time.sleep(SEC_PAUSE)
    return _get(SUBMISSIONS_URL.format(cik=int(cik)), headers=sec_headers()).json()


def fetch_filing(cik: int, accession: str) -> tuple[bytes, bytes | None]:
    """(cover page XML, information table XML or None) of one filing."""
    base = f"{SEC}/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}"
    time.sleep(SEC_PAUSE)
    names = [i["name"] for i in _get(f"{base}/index.json", headers=sec_headers()).json()["directory"]["item"]]
    table = next((n for n in names if n.lower().endswith(".xml") and n != "primary_doc.xml"), None)
    out = []
    for n in ("primary_doc.xml", table):
        time.sleep(SEC_PAUSE)
        out.append(_get(f"{base}/{n}", headers=sec_headers()).content if n else None)
    return out[0], out[1]


def fetch_figi(jobs: list[dict]) -> list[dict]:
    """One OpenFIGI mapping request (free; OPENFIGI_API_KEY raises the limits). Waits when told to slow down."""
    import requests

    key = os.environ.get("OPENFIGI_API_KEY", "").strip()
    for _ in range(4):
        r = requests.post(FIGI_URL, json=jobs, headers={"X-OPENFIGI-APIKEY": key} if key else {}, timeout=60)
        if r.status_code != 429:
            break
        time.sleep(min(float(r.headers.get("retry-after") or 15), 60) + 1)
    if r.status_code != 200:
        raise SourceError(f"OpenFIGI: HTTP {r.status_code}")
    return r.json()


def figi_batch() -> int:
    return 100 if os.environ.get("OPENFIGI_API_KEY", "").strip() else 10
