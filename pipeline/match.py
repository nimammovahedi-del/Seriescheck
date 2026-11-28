"""Find SEC actions that may name a person in the Form D data.

A name match alone is never enough. Each candidate is scored on extra
evidence:

  issuer   another party in the same SEC action has the same name as an
           issuer this person was named on in Form D.
  place    the release text places the person in a state where their Form D
           address is.
  middle   both records carry the same middle initial.

Status:
  strong        issuer evidence (with no conflicting middle initial)
  review        place evidence, or middle initial plus a rare name
  name_only     nothing beyond the name; kept for audit, never published

Only pairs confirmed in review/decisions.jsonl are published. See REVIEW.md.

Usage:
    python -m pipeline.match [--fetch-texts]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
from collections import defaultdict

from .common import ENTITY_WORDS, REVIEW, clean, db, fetch, name_tokens

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan",
    "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota",
    "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "PR": "Puerto Rico", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin",
    "WY": "Wyoming",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS st.release_texts (action_id TEXT PRIMARY KEY, text TEXT);
DROP TABLE IF EXISTS candidates;
CREATE TABLE candidates (
  person_id TEXT, action_id TEXT, party TEXT, status TEXT, evidence TEXT,
  PRIMARY KEY (person_id, action_id)
);
"""


def core_name(entity: str) -> str:
    """Entity name without legal suffixes, for comparing issuers to parties."""
    words = [w for w in clean(entity).split() if w not in ENTITY_WORDS and w not in {"THE", "OF", "AND", "DBA", "FKA"}]
    return " ".join(words)


def issuer_overlap(party_cores: set[str], issuer_cores: set[str]) -> set[str]:
    """Issuers whose core name contains every word of a party's core name, so
    'TSG Capital Advisors LLC' (core 'TSG') meets 'TSG Select Ventures LLC Series 2'."""
    hits = set()
    for pc in party_cores:
        ptoks = pc.split()
        if not ptoks or (len(ptoks) == 1 and len(ptoks[0]) < 3):
            continue
        for ic in issuer_cores:
            itoks = ic.split()
            if all(t in itoks for t in ptoks):
                hits.add(ic)
    return hits


def party_key(name: str) -> tuple[str, str] | None:
    toks = name_tokens(name)
    if len(toks) < 2:
        return None
    mi = toks[1][0] if len(toks) > 2 else ""
    return f"{toks[-1]}|{toks[0]}", mi


FETCH_BUDGET = {"left": 0}


def release_text(con, action_id: str, url: str) -> str:
    row = con.execute("SELECT text FROM release_texts WHERE action_id=?", (action_id,)).fetchone()
    if row:
        return row[0]
    is_pdf = url.lower().endswith(".pdf")
    if FETCH_BUDGET["left"] <= 0 or not url or (is_pdf and not shutil.which("pdftotext")):
        return ""
    FETCH_BUDGET["left"] -= 1
    try:
        raw = fetch(url)
    except Exception as exc:  # noqa: BLE001
        print(f"  could not fetch {url}: {exc}")
        return ""
    if is_pdf:
        res = subprocess.run(["pdftotext", "-l", "6", "-", "-"], input=raw,
                             capture_output=True, timeout=60)
        text = res.stdout.decode("utf-8", "replace")
    else:
        body = raw.decode("utf-8", "replace").split("<main", 1)[-1]
        text = re.sub(r"<[^>]+>", " ", body)
        text = re.sub(r"&nbsp;|&#160;", " ", text)
    text = re.sub(r"\s+", " ", text)[:30000]
    con.execute("INSERT OR REPLACE INTO release_texts VALUES (?,?)", (action_id, text))
    return text


_STATE_ALT = "|".join(sorted(STATES.values(), key=len, reverse=True))
_RESIDENCE = re.compile(
    rf"\b(?:of|in|resident of|resides in|based in|lives in)\s+"
    rf"(?:[A-Z][A-Za-z.'\-]+(?:\s[A-Z][A-Za-z.'\-]+){{0,3}},\s+)?({_STATE_ALT})\b")
_STATE_CODE = {v: k for k, v in STATES.items()}


def states_near(text: str, surname: str) -> set[str]:
    """States given as the person's home within 150 characters after their
    surname, as in 'John Doe, 52, of Austin, Texas'. Court names ('Southern
    District of New York') are skipped."""
    found: set[str] = set()
    for m in re.finditer(rf"\b{re.escape(surname)}\b", text, re.I):
        window = text[m.end(): m.end() + 150]
        for r in _RESIDENCE.finditer(window):
            before = window[max(0, r.start() - 30): r.start()]
            if re.search(r"District|Court|Bankruptcy|Attorney", before, re.I):
                continue
            found.add(_STATE_CODE[r.group(1)])
    return found


def excerpt(text: str, surname: str, width: int = 450, limit: int = 3) -> list[str]:
    """Up to `limit` passages around the surname, for reviewers."""
    out, last_end = [], -1
    for m in re.finditer(rf"\b{re.escape(surname)}\b", text, re.I):
        if m.start() < last_end:
            continue
        a, b = max(0, m.start() - width // 3), min(len(text), m.end() + width)
        out.append(text[a:b])
        last_end = b
        if len(out) == limit:
            break
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch-texts", type=int, default=0, metavar="N",
                    help="fetch up to N release pages not yet stored (needs sec.gov access)")
    args = ap.parse_args(argv)
    FETCH_BUDGET["left"] = args.fetch_texts
    con = db()
    con.executescript(SCHEMA)

    people_by_key: dict[str, list[dict]] = defaultdict(list)
    for p in con.execute("SELECT person_id, name_key, mi, n_issuers FROM persons"):
        people_by_key[p["name_key"]].append(dict(p))

    issuers_of: dict[str, set[str]] = defaultdict(set)
    states_of: dict[str, set[str]] = defaultdict(set)
    for r in con.execute("SELECT person_id, issuer, state FROM person_records"):
        if r["issuer"]:
            issuers_of[r["person_id"]].add(core_name(r["issuer"]))
        if r["state"]:
            states_of[r["person_id"]].add(r["state"].strip().upper())

    actions = {a["action_id"]: dict(a) for a in con.execute("SELECT * FROM actions")}
    parties: dict[str, list[dict]] = defaultdict(list)
    for p in con.execute("SELECT * FROM action_parties"):
        parties[p["action_id"]].append(dict(p))

    counts: dict[str, int] = defaultdict(int)
    for action_id, plist in parties.items():
        entity_cores = {core_name(p["party"]) for p in plist if p["is_entity"]} - {""}
        for p in plist:
            if p["is_entity"]:
                continue
            pk = party_key(p["party"])
            if not pk:
                continue
            key, party_mi = pk
            matches = people_by_key.get(key, [])
            if len(matches) > 25:
                # A very common name ("John Smith"): too many people share it
                # for a name-based lead to mean anything without other evidence.
                matches = [m for m in matches
                           if issuer_overlap(entity_cores, issuers_of[m["person_id"]])]
            for person in matches:
                if party_mi and person["mi"] and party_mi != person["mi"]:
                    continue
                evidence = []
                shared = issuer_overlap(entity_cores, issuers_of[person["person_id"]])
                if shared:
                    evidence.append({"type": "issuer", "value": sorted(shared)})
                if party_mi and party_mi == person["mi"]:
                    evidence.append({"type": "middle", "value": party_mi})
                if p["confidence"] != "clean":
                    evidence.append({"type": "caution", "value": "name read from a shared surname"})
                status = "strong" if shared else "name_only"
                text = release_text(con, action_id, actions[action_id]["url"])
                near = states_near(text, key.split("|")[0]) if text else set()
                overlap = near & states_of[person["person_id"]]
                if overlap:
                    evidence.append({"type": "place", "value": sorted(overlap)})
                elif near:
                    evidence.append({"type": "place_conflict", "value": sorted(near)})
                if status == "name_only":
                    if overlap:
                        status = "review"
                    elif not near and party_mi and party_mi == person["mi"] \
                            and len(people_by_key[key]) == 1:
                        status = "review"
                con.execute("INSERT OR REPLACE INTO candidates VALUES (?,?,?,?,?)", (
                    person["person_id"], action_id, p["party"], status, json.dumps(evidence)))
                counts[status] += 1
        con.commit()
    print(dict(counts))
    write_queue(con)


def write_queue(con) -> None:
    """Write candidates that still need a decision to review/queue.jsonl."""
    REVIEW.mkdir(exist_ok=True)
    decided = load_decisions(con)
    out = REVIEW / "queue.jsonl"
    n = 0
    with out.open("w") as fh:
        for c in con.execute("""
            SELECT c.*, p.name, p.slug, p.places, a.date, a.url, a.respondents, a.kind
            FROM candidates c JOIN persons p USING (person_id) JOIN actions a USING (action_id)
            WHERE c.status IN ('strong', 'review') ORDER BY c.status, a.date DESC"""):
            if (c["person_id"], c["action_id"]) in decided:
                continue
            issuers = [r[0] for r in con.execute(
                "SELECT DISTINCT issuer FROM person_records WHERE person_id=? LIMIT 20",
                (c["person_id"],))]
            row = con.execute("SELECT text FROM release_texts WHERE action_id=?",
                              (c["action_id"],)).fetchone()
            surname = c["party"].split()[-1]
            fh.write(json.dumps({
                "person_id": c["person_id"], "action_id": c["action_id"],
                "release_excerpt": excerpt(row[0], surname) if row else [],
                "status": c["status"], "evidence": json.loads(c["evidence"]),
                "person_name": c["name"], "person_places": json.loads(c["places"]),
                "person_issuers": issuers, "action_date": c["date"],
                "action_kind": c["kind"], "action_respondents": c["respondents"],
                "action_url": c["url"],
            }) + "\n")
            n += 1
    print(f"{n} candidates waiting for review in {out}")


def load_decisions(con=None) -> dict[tuple[str, str], dict]:
    """Decisions keyed by (person_id, action_id); the last line for a pair wins.

    A person_id is a hash of the person's earliest filing record, so it changes
    when older filings are loaded. With a database connection, decisions made
    under an old id are moved to the person who now holds that record.
    """
    path = REVIEW / "decisions.jsonl"
    out: dict[tuple[str, str], dict] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                d = json.loads(line)
                out[(d["person_id"], d["action_id"])] = d   # last decision wins
    if con is None or not out:
        return out
    known = {r[0] for r in con.execute("SELECT person_id FROM persons")}
    stale = {pid for pid, _ in out if pid not in known}
    if not stale:
        return out
    alias: dict[str, str] = {}
    for acc, seq, pid in con.execute("SELECT accessionnumber, seq, person_id FROM person_records"):
        h = hashlib.sha1(f"{acc}:{seq}".encode()).hexdigest()[:12]
        if h in stale:
            alias[h] = pid
    # Decisions made under a current id win over ones carried over from an old id.
    moved = {k: d for k, d in out.items() if k[0] not in stale}
    for (pid, aid), d in out.items():
        if pid in alias and (alias[pid], aid) not in moved:
            moved[(alias[pid], aid)] = {**d, "person_id": alias[pid], "former_person_id": pid}
    print(f"decisions: {len(alias)} of {len(stale)} older person ids carried over to current ids")
    return moved

if __name__ == "__main__":
    main()
