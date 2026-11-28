"""Group Form D related-person rows into people.

Form D gives no person identifier, only a name and an address typed by the
filer. Two rows are treated as the same person only when the full first and
last names agree, the middle initials do not conflict, and at least one of
these also agrees:

  * the same issuer (CIK), e.g. a person named on a fund's amendments, or
  * the same street address and ZIP code, or
  * the same city and state, when both rows carry the same middle initial.

This errs on the side of splitting one real person into two records rather
than merging two different people, because a false merge could attach one
person's history to someone else.
"""
from __future__ import annotations

import hashlib
import itertools
import re
import json
from collections import defaultdict
from datetime import datetime

from .common import clean, db, looks_like_entity, middle_initial, person_key, slugify

SCHEMA = """
DROP TABLE IF EXISTS person_records;
DROP TABLE IF EXISTS persons;
CREATE TABLE person_records (
  person_id TEXT, accessionnumber TEXT, seq TEXT, filing_date TEXT,
  cik TEXT, issuer TEXT, roles TEXT, city TEXT, state TEXT, form TEXT
);
CREATE TABLE persons (
  person_id TEXT PRIMARY KEY, slug TEXT, name TEXT, name_key TEXT, mi TEXT,
  n_filings INTEGER, n_issuers INTEGER, first_date TEXT, last_date TEXT,
  places TEXT
);
"""


_ISO = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})")
_US = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})")


def iso(d: str) -> str:
    """Normalise the date formats used across Form D data sets to YYYY-MM-DD.

    Recent files use 30-SEP-2026; older ones use forms such as 2016-03-07,
    2016-03-07 00:00:00 or 3/7/2016 12:00:00 AM.
    """
    d = (d or "").strip()
    m = _ISO.match(d)
    if m:
        return f"{int(m[1]):04d}-{int(m[2]):02d}-{int(m[3]):02d}"
    if re.fullmatch(r"(19|20)\d{6}", d):
        return f"{d[:4]}-{d[4:6]}-{d[6:]}"
    m = _US.match(d)
    if m:
        return f"{int(m[3]):04d}-{int(m[1]):02d}-{int(m[2]):02d}"
    for fmt in ("%d-%b-%Y", "%d-%b-%y", "%d %b %Y", "%b %d %Y"):
        try:
            return datetime.strptime(d.split(" 00:")[0].title(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return d


def street_key(street: str, zipcode: str) -> str:
    s = clean(street)
    z = clean(zipcode)[:5]
    return f"{s}|{z}" if s and z else ""


class Clusters:
    def __init__(self, n: int, mis: list[str]):
        self.parent = list(range(n))
        self.mi = [{m} if m else set() for m in mis]

    def find(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        merged = self.mi[ra] | self.mi[rb]
        if len(merged) > 1:   # two different middle initials: different people
            return
        self.parent[rb] = ra
        self.mi[ra] = merged


ROWS_SQL = """
SELECT r.accessionnumber, r.relatedperson_seq_key AS seq, r.firstname, r.middlename,
       r.lastname, r.street1, r.city, r.stateorcountry AS state, r.zipcode,
       r.relationship_1, r.relationship_2, r.relationship_3,
       s.filing_date, i.cik, i.entityname
FROM relatedpersons r
JOIN submission s ON s.accessionnumber = r.accessionnumber
LEFT JOIN issuers i ON i.accessionnumber = r.accessionnumber
                   AND i.is_primaryissuer_flag = 'YES'
WHERE s.testorlive = 'LIVE' OR s.testorlive IS NULL
"""

# Crowdfunding offerings (Form C and amendments): the people who signed for the
# issuer. Form C gives no address for them, so these rows join a person only
# through the same issuer (CIK).
CF_ROWS_SQL = """
SELECT g.accession_number AS accessionnumber, 'C' || g.id AS seq, g.personsignature AS signature,
       g.persontitle AS title, s.filing_date, s.cik, i.nameofissuer AS entityname
FROM cf_signature g
JOIN cf_submission s ON s.accession_number = g.accession_number
LEFT JOIN cf_issuer i ON i.accession_number = g.accession_number
WHERE s.submission_type IN ('C', 'C/A')
"""


def table_exists(con, name: str) -> bool:
    return bool(con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone())


def cf_rows(con):
    """Form C signature rows in the same shape as Form D related-person rows."""
    if not all(table_exists(con, t) for t in ("cf_signature", "cf_submission", "cf_issuer")):
        return
    for row in con.execute(CF_ROWS_SQL):
        sig = re.sub(r"^\s*/s/\s*|\s*/s/\s*$", "", row["signature"] or "", flags=re.I).strip()
        sig = sig.split(",")[0] if re.search(r",\s*(CEO|President|Founder|Director|Manager)", sig, re.I) else sig
        toks = sig.split()
        if len(toks) < 2:
            continue
        yield {"accessionnumber": row["accessionnumber"], "seq": row["seq"],
               "firstname": toks[0], "middlename": " ".join(toks[1:-1]), "lastname": toks[-1],
               "street1": "", "city": "", "state": "", "zipcode": "",
               "relationship_1": (row["title"] or "").strip(), "relationship_2": "", "relationship_3": "",
               "filing_date": row["filing_date"], "cik": row["cik"], "entityname": row["entityname"], "form": "C"}


def main() -> None:
    con = db()
    blocks: dict[str, list[dict]] = defaultdict(list)
    bad_dates: dict[str, int] = {}
    n = 0
    rows_iter = ({**dict(row), "form": "D"} for row in con.execute(ROWS_SQL))
    for r in itertools.chain(rows_iter, cf_rows(con)):
        if looks_like_entity(r["firstname"], r["lastname"]):
            continue
        key = person_key(r["firstname"], r["lastname"])
        if not key:
            continue
        r["mi"] = middle_initial(r["firstname"], r["middlename"])
        r["filing_date"] = iso(r["filing_date"] or "")
        if not _ISO.match(r["filing_date"]):
            bad_dates[r["filing_date"][:24]] = bad_dates.get(r["filing_date"][:24], 0) + 1
        blocks[key].append(r)
        n += 1
    print(f"{n} person rows in {len(blocks)} name blocks")
    if bad_dates:
        top = sorted(bad_dates.items(), key=lambda kv: -kv[1])[:8]
        print(f"WARNING: {sum(bad_dates.values())} filing dates not understood, e.g. {top}")

    con.executescript(SCHEMA)
    people = 0
    for key, rows in blocks.items():
        cl = Clusters(len(rows), [r["mi"] for r in rows])
        by_attr: dict[tuple, list[int]] = defaultdict(list)
        for i, r in enumerate(rows):
            if r["cik"]:
                by_attr[("cik", r["cik"])].append(i)
            sk = street_key(r["street1"], r["zipcode"])
            if sk:
                by_attr[("street", sk)].append(i)
            if r["mi"] and r["city"]:
                by_attr[("city", clean(r["city"]), clean(r["state"]), r["mi"])].append(i)
        # Link strong evidence first, so the middle-initial guard sees the
        # most reliable clusters before weaker links are tried.
        for kind in ("cik", "street", "city"):
            for attr, idx in by_attr.items():
                if attr[0] == kind:
                    for j in idx[1:]:
                        cl.union(idx[0], j)

        groups: dict[int, list[dict]] = defaultdict(list)
        for i, r in enumerate(rows):
            groups[cl.find(i)].append(r)
        for members in groups.values():
            people += 1
            anchor = min(f"{m['accessionnumber']}:{m['seq']}" for m in members)
            pid = hashlib.sha1(anchor.encode()).hexdigest()[:12]
            latest = max(members, key=lambda m: m["filing_date"])
            mi = next((m["mi"] for m in members if m["mi"]), "")
            first = latest["firstname"].strip().split()[0].title()
            last = latest["lastname"].strip().title()
            name = f"{first} {mi + '. ' if mi else ''}{last}"
            places = sorted({f"{m['city'].strip().title()}, {m['state'].strip()}"
                             for m in members if m["city"]})
            dates = sorted(m["filing_date"] for m in members)
            for m in members:
                roles = ", ".join(x for x in (m["relationship_1"], m["relationship_2"],
                                              m["relationship_3"]) if x)
                con.execute("INSERT INTO person_records VALUES (?,?,?,?,?,?,?,?,?,?)", (
                    pid, m["accessionnumber"], m["seq"], m["filing_date"], m["cik"],
                    m["entityname"], roles, m["city"], m["state"], m["form"]))
            con.execute("INSERT INTO persons VALUES (?,?,?,?,?,?,?,?,?,?)", (
                pid, f"{slugify(name)}-{pid[:6]}", name, key, mi, len(members),
                len({m["cik"] for m in members if m["cik"]}), dates[0], dates[-1],
                json.dumps(places[:10])))
    con.execute("CREATE INDEX ix_pr_person ON person_records(person_id)")
    con.execute("CREATE INDEX ix_pr_cik ON person_records(cik)")
    con.execute("CREATE INDEX ix_persons_key ON persons(name_key)")
    con.commit()
    print(f"{people} people")


if __name__ == "__main__":
    main()
