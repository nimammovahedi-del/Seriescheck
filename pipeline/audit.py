"""Coverage report: what the data holds and where it is thin. Writes review/audit.json.

Usage:
    python -m pipeline.audit
"""
from __future__ import annotations

import json
from collections import Counter

from .common import REVIEW, db
from .match import load_decisions  # noqa: F401  (keeps import side effects aligned with the build)
from .match_recipients import load_recipient_decisions


def q(con, sql: str, args=()):
    try:
        return [tuple(r) for r in con.execute(sql, args).fetchall()]
    except Exception as exc:  # noqa: BLE001
        return [("error", str(exc))]


def main() -> None:
    con = db()
    out: dict = {}
    out["formd_quarters"] = [r[0] for r in q(con, "SELECT DISTINCT quarter FROM submission ORDER BY 1")]
    out["formd_filings_by_year"] = q(con, "SELECT substr(filing_date,1,4) y, COUNT(DISTINCT accessionnumber) FROM person_records WHERE form='D' GROUP BY y ORDER BY y")
    out["formc_filings_by_year"] = q(con, "SELECT substr(filing_date,1,4) y, COUNT(DISTINCT accessionnumber) FROM person_records WHERE form='C' GROUP BY y ORDER BY y")
    out["related_person_rows"] = q(con, "SELECT COUNT(*) FROM relatedpersons")
    out["person_records"] = q(con, "SELECT form, COUNT(*), SUM(city IS NULL OR city=''), SUM(state IS NULL OR state='') FROM person_records GROUP BY form")
    out["persons"] = q(con, "SELECT COUNT(*), SUM(n_filings=1), SUM(places IS NULL OR places='' OR places='[]') FROM persons")
    out["recipients"] = q(con, "SELECT COUNT(*), SUM(recipientcrdnumber IS NOT NULL AND recipientcrdnumber NOT IN ('','None','none','N/A','0')) FROM recipients")
    out["cf_signers"] = q(con, "SELECT COUNT(*) FROM cf_signature")
    out["rega_submissions"] = q(con, "SELECT COUNT(*) FROM ra_submission")
    out["actions_by_kind_year"] = q(con, "SELECT kind, substr(date,1,4) y, COUNT(*) FROM actions GROUP BY kind, y ORDER BY kind, y")
    out["actions_no_date"] = q(con, "SELECT kind, COUNT(*) FROM actions WHERE date IS NULL OR date='' GROUP BY kind")
    out["actions_no_parties"] = q(con, "SELECT a.kind, COUNT(*) FROM actions a WHERE NOT EXISTS (SELECT 1 FROM action_parties p WHERE p.action_id=a.action_id) GROUP BY a.kind")
    out["parties"] = q(con, "SELECT is_entity, confidence, COUNT(*) FROM action_parties GROUP BY is_entity, confidence")
    out["release_texts_by_kind"] = q(con, "SELECT a.kind, COUNT(*), SUM(t.text IS NOT NULL AND t.text != '') FROM actions a LEFT JOIN release_texts t ON t.action_id=a.action_id GROUP BY a.kind")
    out["doc_texts"] = q(con, "SELECT a.kind, COUNT(DISTINCT d.action_id), SUM(d.text != '') FROM doc_texts d JOIN actions a ON a.action_id=d.action_id GROUP BY a.kind")
    out["candidates_by_status_kind"] = q(con, "SELECT c.status, a.kind, COUNT(*) FROM candidates c JOIN actions a ON a.action_id=c.action_id GROUP BY c.status, a.kind")
    out["candidates_text"] = q(con, """SELECT c.status, a.kind,
        SUM(EXISTS (SELECT 1 FROM release_texts t WHERE t.action_id=c.action_id AND t.text != '')),
        SUM(EXISTS (SELECT 1 FROM doc_texts d WHERE d.action_id=c.action_id AND d.text != '')),
        COUNT(*) FROM candidates c JOIN actions a ON a.action_id=c.action_id GROUP BY c.status, a.kind""")
    out["actions_with_candidates_no_text"] = q(con, """SELECT a.kind, COUNT(DISTINCT a.action_id) FROM actions a
        JOIN candidates c ON c.action_id=a.action_id
        WHERE NOT EXISTS (SELECT 1 FROM release_texts t WHERE t.action_id=a.action_id AND t.text != '') GROUP BY a.kind""")
    out["admin_by_month_2024_2026"] = q(con, "SELECT substr(date,1,7) m, COUNT(*) FROM actions WHERE kind='admin' AND date >= '2024-01' GROUP BY m ORDER BY m")
    out["lit_by_month_2024_2026"] = q(con, "SELECT substr(date,1,7) m, COUNT(*) FROM actions WHERE kind='litigation' AND date >= '2024-01' GROUP BY m ORDER BY m")
    out["candidate_people"] = q(con, "SELECT COUNT(DISTINCT person_id) FROM candidates")
    dec = Counter()
    for line in (REVIEW / "decisions.jsonl").read_text().splitlines():
        if line.strip():
            dec[json.loads(line)["decision"]] += 1
    out["person_decision_lines"] = dict(dec)
    rec = Counter(d["decision"] for d in load_recipient_decisions().values())
    out["recipient_decisions"] = dict(rec)
    labels = {}
    p = REVIEW / "action_labels.jsonl"
    if p.exists():
        for line in p.read_text().splitlines():
            if line.strip():
                d = json.loads(line)
                labels[d["action_id"]] = d
    confirmed_actions = set()
    for line in (REVIEW / "decisions.jsonl").read_text().splitlines():
        if line.strip():
            d = json.loads(line)
            if d["decision"] == "confirmed":
                confirmed_actions.add(d["action_id"])
    out["linked_actions"] = len(confirmed_actions)
    out["linked_actions_unlabelled"] = len(confirmed_actions - set(labels))
    out["linked_unlabelled_by_kind"] = dict(Counter(a.split(":")[0] for a in confirmed_actions - set(labels)))
    REVIEW.mkdir(exist_ok=True)
    (REVIEW / "audit.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out)[:4000])


if __name__ == "__main__":
    main()
