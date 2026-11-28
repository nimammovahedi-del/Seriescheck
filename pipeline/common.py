"""Shared settings and helpers for the Seriescheck pipeline.

Everything here runs at build time (locally or in GitHub Actions). Nothing in
this package runs when a visitor loads the site.
"""
from __future__ import annotations

import os
import re
import sqlite3
import time
import unicodedata
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("SERIESCHECK_DATA", ROOT / "data"))
RAW = DATA / "raw"
DB_PATH = DATA / "seriescheck.db"     # rebuilt from the raw zips on every run
STATE_PATH = DATA / "state.db"        # SEC actions and fetched release texts, kept between runs
DIST = Path(os.environ.get("SERIESCHECK_DIST", ROOT / "dist"))
REVIEW = Path(os.environ.get("SERIESCHECK_REVIEW", ROOT / "review"))

SITE_NAME = "Seriescheck"
SITE_URL = "https://seriescheck.pages.dev"
# The SEC asks automated clients to identify themselves with a contact email.
# https://www.sec.gov/os/accessing-edgar-data
SEC_CONTACT = os.environ.get("SEC_CONTACT", "benswolo7776@gmail.com")
USER_AGENT = f"{SITE_NAME} research tool {SEC_CONTACT}"

_last_request = 0.0


def fetch(url: str, *, min_interval: float = 0.5, retries: int = 4) -> bytes:
    """GET a URL politely: declared User-Agent, at most 2 requests a second,
    retries with backoff. The SEC limit is 10 a second; we stay far below it."""
    global _last_request
    for attempt in range(retries):
        wait = _last_request + min_interval - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_request = time.time()
        req = urllib.request.Request(url, headers={
            "User-Agent": USER_AGENT,
            "Accept-Encoding": "identity",
        })
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001
            if attempt == retries - 1:
                raise
            delay = 2 ** (attempt + 1)
            print(f"  retry {attempt + 1} for {url} in {delay}s ({exc})")
            time.sleep(delay)
    raise RuntimeError("unreachable")


def db(path: Path = DB_PATH, attach_state: bool = True) -> sqlite3.Connection:
    """Open the main database, with the state database attached as `st`.
    Unqualified table names resolve to whichever database holds them."""
    DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    if attach_state and path != STATE_PATH:
        con.execute("ATTACH DATABASE ? AS st", (str(STATE_PATH),))
    return con


def state_db() -> sqlite3.Connection:
    return db(STATE_PATH, attach_state=False)


# ---------------------------------------------------------------- names

SUFFIXES = {"JR", "SR", "II", "III", "IV", "V", "ESQ", "MD", "PHD", "CPA",
            "CFA", "DDS", "DO", "JD", "MBA", "RN", "PE", "DR", "MR", "MRS", "MS"}

ENTITY_WORDS = {
    "LLC", "INC", "LP", "LLP", "LTD", "CORP", "CORPORATION", "COMPANY", "CO",
    "FUND", "FUNDS", "TRUST", "CAPITAL", "PARTNERS", "HOLDINGS", "GROUP",
    "MANAGEMENT", "ADVISORS", "ADVISERS", "VENTURES", "BANK", "PLC", "GMBH",
    "SA", "AG", "NV", "BV", "LIMITED", "ASSOCIATES", "INVESTMENTS",
    "SECURITIES", "FINANCIAL", "FOUNDATION", "ENTERPRISES", "PARTNERSHIP",
    "MANAGER", "GP", "SPV", "SERIES", "PORTFOLIO", "ADVISORY", "EXCHANGE",
    "TRADING", "MEDIA", "SYSTEMS", "SOLUTIONS", "TECHNOLOGIES", "LENDING",
    "PROPERTIES", "REALTY", "ESTATE", "ENERGY", "RESOURCES", "INTERNATIONAL",
    "GLOBAL", "INDUSTRIES", "LABS", "PTY", "BHD", "SRL", "SAS", "KG",
}


def clean(text: str | None) -> str:
    """Uppercase ASCII, punctuation removed, single spaces."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode()
    text = re.sub(r"[^A-Za-z0-9 ]+", " ", text.upper())
    return re.sub(r"\s+", " ", text).strip()


def name_tokens(text: str | None) -> list[str]:
    return [t for t in clean(text).split() if t not in SUFFIXES]


def looks_like_entity(*parts: str | None) -> bool:
    words = set(clean(" ".join(p or "" for p in parts)).split())
    return bool(words & ENTITY_WORDS)


def person_key(first: str | None, last: str | None) -> str | None:
    """Blocking key for people: full first name + full last name.
    Returns None when the record is not a usable person name."""
    f = name_tokens(first)
    l = name_tokens(last)
    if not f or not l:
        return None
    if f[0] in {"NA", "NONE", "N"}:
        return None
    return f"{l[-1]}|{f[0]}"


def middle_initial(first: str | None, middle: str | None) -> str:
    """Middle initial if one is given, either in the middle field or as a
    second token of the first-name field ("JOHN A")."""
    m = name_tokens(middle)
    if m:
        return m[0][0]
    f = name_tokens(first)
    if len(f) > 1:
        return f[1][0]
    return ""


def slugify(text: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", text.lower())).strip("-")
