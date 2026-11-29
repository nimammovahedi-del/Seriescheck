"""Load California DFPI securities orders from its monthly enforcement summaries.

DFPI publishes a PDF each month ("Summary of Enforcement Actions and
Non-Enforcement Issued Actions"). Its robots.txt opts out of AI crawlers, so the
site is never crawled: Nima approved reading only these monthly summary PDFs
(2026-11-29). Each table row was copied into sources/ca_dfpi.jsonl with its
subjects, places, actions, date, charging sections and case summary.

Only securities matters are loaded, leaving out administrative revocations (see
ADMINISTRATIVE) (Corporate Securities Law, broker-dealers,
investment and commodity advisers). They go into the actions table with kind
"ca", and the row's own text is stored as the record text, so the matcher and
the reviews never fetch anything from dfpi.ca.gov.

Usage:
    python -m pipeline.load_ca
"""
from __future__ import annotations

import hashlib
import json
import re

from .common import ROOT, state_db
from .fetch_actions import SCHEMA, save

SOURCE = ROOT / "sources" / "ca_dfpi.jsonl"


def row_text(r: dict) -> str:
    parts = ["; ".join(r["subjects"]), "; ".join(r.get("places", [])), r.get("action", ""),
             r.get("violations", ""), r.get("summary", "")]
    return re.sub(r"\s+", " ", " | ".join(p for p in parts if p)).strip()


# Not misconduct findings, so never linked to anyone: certificates summarily revoked
# for unpaid fees, missed filings, or because the firm stopped operating or could
# not be found (Corporations Code 25242(b), 25242(c)(1), 25608(q)); orders setting
# those aside; and DFPI's part in a broker's own request to expunge complaints.
ADMINISTRATIVE = re.compile(r"Expungement|^\W*(Order )?(Summarily Revoking|Setting Aside)", re.I)


def administrative(r: dict) -> bool:
    return bool(ADMINISTRATIVE.search(r.get("action", "")))


def load_rows() -> list[dict]:
    if not SOURCE.exists():
        return []
    rows = [json.loads(l) for l in SOURCE.read_text().splitlines() if l.strip()]
    out, seen = [], set()
    for r in rows:
        if not r.get("securities") or not r.get("subjects") or not r.get("date") or administrative(r):
            continue
        month = r["date"][:7]
        # stable id: the same row keeps its id when other rows are added
        h = hashlib.sha1(("|".join(sorted(r["subjects"])) + r["date"]).encode()).hexdigest()[:6]
        aid = f"ca:{r['date']}-{h}"
        if aid in seen:
            continue
        seen.add(aid)
        out.append({"action_id": aid, "kind": "ca", "release_no": f"DFPI {r.get('month', month)}",
                    "date": r["date"], "respondents": "; ".join(r["subjects"]), "url": r["pdf"],
                    "file_number": "", "documents": "", "_text": row_text(r)})
    return out


def main() -> None:
    rows = load_rows()
    con = state_db()
    con.executescript(SCHEMA)
    con.execute("CREATE TABLE IF NOT EXISTS release_texts (action_id TEXT PRIMARY KEY, text TEXT)")
    con.execute("DELETE FROM action_parties WHERE action_id LIKE 'ca:%'")
    con.execute("DELETE FROM actions WHERE kind='ca'")
    save(con, rows)
    for r in rows:
        con.execute("INSERT OR REPLACE INTO release_texts VALUES (?,?)", (r["action_id"], r["_text"]))
    con.commit()
    print(f"ca: {len(rows)} securities orders from DFPI monthly summaries")


if __name__ == "__main__":
    main()
