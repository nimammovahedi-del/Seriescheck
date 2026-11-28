"""Load Form D quarterly zips (and the crowdfunding and Regulation A zips)
into SQLite.

Each zip holds tab-separated files (FORMDSUBMISSION, ISSUERS, OFFERING,
RELATEDPERSONS, RECIPIENTS, SIGNATURES). Columns are loaded as-is, lowercased,
so a new SEC column never breaks the load. A quarter is replaced as a whole
when it is loaded again.
"""
from __future__ import annotations

import csv
import io
import sys
import zipfile

from .common import RAW, db

csv.field_size_limit(sys.maxsize)

TABLES = {
    "FORMDSUBMISSION": "submission",
    "ISSUERS": "issuers",
    "OFFERING": "offering",
    "RELATEDPERSONS": "relatedpersons",
    "RECIPIENTS": "recipients",
    "SIGNATURES": "signatures",
}

# Crowdfunding (Form C) and Regulation A: only the files the site uses, matched
# on the exact file name.
EXACT = {
    "FORM_C_SUBMISSION": "cf_submission",
    "FORM_C_ISSUER_INFORMATION": "cf_issuer",
    "FORM_C_SIGNATURE": "cf_signature",
    "FORM_C_DISCLOSURE": "cf_disclosure",
    "REG_A_SUBMISSION": "ra_submission",
    "REG_A_EMPLOYEES_INFO": "ra_issuer",
    "REG_A_ISSUER_INFO": "ra_address",
    "REG_A_SUMMARY_INFO": "ra_summary",
}
DIRS = {"formd": "*_d.zip", "cf": "*_cf.zip", "rega": "*_rega.zip"}


def table_for(member: str) -> str | None:
    base = member.rsplit("/", 1)[-1].upper()
    stem = base.rsplit(".", 1)[0]
    if stem in EXACT:
        return EXACT[stem]
    if stem.startswith(("FORM_C", "REG_A")):
        return None
    for stem, table in TABLES.items():
        if base.startswith(stem):
            return table
    return None


def ensure_table(con, table: str, columns: list[str]) -> None:
    con.execute(f'CREATE TABLE IF NOT EXISTS {table} (quarter TEXT)')
    have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
    for col in columns:
        if col not in have:
            con.execute(f'ALTER TABLE {table} ADD COLUMN "{col}" TEXT')


def load_zip(con, path) -> dict[str, int]:
    quarter = path.name.split("_")[0].lower()
    counts: dict[str, int] = {}
    with zipfile.ZipFile(path) as zf:
        for member in zf.namelist():
            table = table_for(member)
            if not table:
                continue
            raw = zf.read(member)
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = raw.decode("latin-1")
            reader = csv.reader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE)
            header = [h.strip().lower() for h in next(reader)]
            ensure_table(con, table, header)
            con.execute(f"DELETE FROM {table} WHERE quarter = ?", (quarter,))
            cols = ", ".join(f'"{c}"' for c in header)
            marks = ", ".join("?" for _ in header)
            rows = []
            for row in reader:
                if len(row) < len(header):
                    row += [""] * (len(header) - len(row))
                rows.append([quarter] + [v.strip() for v in row[: len(header)]])
            con.executemany(
                f"INSERT INTO {table} (quarter, {cols}) VALUES (?, {marks})", rows)
            counts[table] = len(rows)
    return counts


def index(con) -> None:
    for table in [*TABLES.values(), *EXACT.values()]:
        exists = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        if exists:
            cols = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
            col = "accessionnumber" if "accessionnumber" in cols else "accession_number"
            if col in cols:
                con.execute(f"CREATE INDEX IF NOT EXISTS ix_{table}_acc ON {table}({col})")


def main() -> None:
    con = db()
    if not sorted((RAW / "formd").glob("*_d.zip")):
        sys.exit("No zips in data/raw/formd. Run pipeline.fetch_formd first.")
    zips = [p for kind, pattern in DIRS.items() for p in sorted((RAW / kind).glob(pattern))]
    for path in zips:
        counts = load_zip(con, path)
        con.commit()
        print(path.name, counts)
    index(con)
    con.commit()


if __name__ == "__main__":
    main()
