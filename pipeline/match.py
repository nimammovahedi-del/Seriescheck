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
    python -m pipeline.match [--fetch-texts N] [--fetch-docs N]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
from collections import defaultdict

from urllib.parse import urljoin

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
CREATE TABLE IF NOT EXISTS st.doc_texts (action_id TEXT, url TEXT, label TEXT, text TEXT, PRIMARY KEY (action_id, url));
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
# Never fetched: DFPI opts out of AI crawlers; its rows come from sources/ca_dfpi.jsonl.
NO_FETCH = re.compile(r"(^|//)([^/]*\.)?dfpi\.ca\.gov", re.I)


def release_text(con, action_id: str, url: str) -> str:
    row = con.execute("SELECT text FROM release_texts WHERE action_id=?", (action_id,)).fetchone()
    if row:
        return row[0]
    is_pdf = url.lower().endswith(".pdf")
    if NO_FETCH.search(url or ""):
        return ""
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


# ------------------------------------------------------------ full documents

DOC_BUDGET = {"left": 0}
_DOC_HINT = re.compile(r"complaint|order|judgment|judgement|opinion|decision|information|indictment", re.I)


def pdf_text(raw: bytes, pages: int = 60) -> str:
    res = subprocess.run(["pdftotext", "-l", str(pages), "-layout", "-", "-"], input=raw,
                         capture_output=True, timeout=120)
    return re.sub(r"\s+", " ", res.stdout.decode("utf-8", "replace"))


def doc_links(action: dict) -> list[tuple[str, str]]:
    """PDFs that hold the case itself: the complaint, order or judgment.
    From the listing's document links, or from the release page."""
    found: list[tuple[str, str]] = []
    if action.get("kind") == "ca" or NO_FETCH.search(action.get("url") or ""):
        return []
    for line in (action.get("documents") or "").splitlines():
        label, _, url = line.rpartition("|")
        if url.lower().endswith(".pdf"):
            found.append((label or "document", url))
    url = action.get("url") or ""
    if url.lower().endswith(".pdf"):
        found.insert(0, ("order", url))
    elif url and not found:
        try:
            page = fetch(url).decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            print(f"  could not fetch {url}: {exc}")
            return []
        for href, label in re.findall(r"""href=["']([^"']+\.pdf)["'][^>]*>(.*?)</a>""", page, re.S):
            if "/files/litigation/" in href:
                found.append((re.sub(r"<[^>]+>|\s+", " ", label).strip() or "document", urljoin(url, href)))
    seen, out = set(), []
    for label, u in sorted(found, key=lambda x: not _DOC_HINT.search(x[0] + x[1])):
        if u not in seen:
            seen.add(u)
            out.append((label, u))
    return out[:2]


def fetch_docs(con, action_ids: list[str]) -> int:
    """Fetch and store the full text of the case documents for these actions."""
    have = {r[0] for r in con.execute("SELECT DISTINCT action_id FROM doc_texts")}
    n = 0
    for aid in action_ids:
        if aid in have:
            continue
        if DOC_BUDGET["left"] <= 0 or not shutil.which("pdftotext"):
            break
        action = dict(con.execute("SELECT * FROM actions WHERE action_id=?", (aid,)).fetchone())
        links = doc_links(action)
        DOC_BUDGET["left"] -= 1
        if not links:
            con.execute("INSERT OR REPLACE INTO doc_texts VALUES (?,?,?,?)", (aid, "", "none found", ""))
        for label, url in links:
            try:
                text = pdf_text(fetch(url))
            except Exception as exc:  # noqa: BLE001
                print(f"  could not fetch {url}: {exc}")
                text = ""
            con.execute("INSERT OR REPLACE INTO doc_texts VALUES (?,?,?,?)", (aid, url, label, text[:120_000]))
        n += 1
        if n % 50 == 0:
            con.commit()
            print(f"  documents: {n} actions fetched")
    con.commit()
    return n


def focused_excerpts(text: str, surname: str, hints: list[str], width: int = 600, limit: int = 4) -> list[str]:
    """Passages around the surname that also mention one of the hints (issuer
    names, cities), then the first other mentions, up to `limit`."""
    spans = []
    for m in re.finditer(rf"\b{re.escape(surname)}\b", text, re.I):
        a, b = max(0, m.start() - width // 2), min(len(text), m.end() + width // 2)
        window = text[a:b]
        score = sum(1 for h in hints if h and re.search(rf"\b{re.escape(h)}\b", window, re.I))
        spans.append((score, a, b))
    picked: list[tuple[int, int]] = []
    for score, a, b in sorted(spans, key=lambda x: (-x[0], x[1])):
        if any(a < pb and b > pa for pa, pb in picked):
            continue
        picked.append((a, b))
        if len(picked) == limit:
            break
    return [text[a:b] for a, b in sorted(picked)]


def person_hints(con, person_id: str) -> list[str]:
    hints = set()
    for issuer, city in con.execute("SELECT DISTINCT issuer, city FROM person_records WHERE person_id=?", (person_id,)):
        core = core_name(issuer or "")
        if core:
            hints.add(core.split()[0] if len(core.split()[0]) > 3 else core)
            hints.add(core)
        if city:
            hints.add(city.strip())
    return sorted(h for h in hints if len(h) > 3)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch-texts", type=int, default=0, metavar="N",
                    help="fetch up to N release pages not yet stored (needs sec.gov access)")
    ap.add_argument("--fetch-docs", type=int, default=0, metavar="N",
                    help="fetch the complaint/order PDFs for up to N actions in the review queue")
    args = ap.parse_args(argv)
    FETCH_BUDGET["left"] = args.fetch_texts
    DOC_BUDGET["left"] = args.fetch_docs
    con = db()
    con.executescript(SCHEMA)

    people_by_key: dict[str, list[dict]] = defaultdict(list)
    for p in con.execute("SELECT person_id, name_key, mi, n_issuers FROM persons"):
        people_by_key[p["name_key"]].append(dict(p))

    issuers_of: dict[str, set[str]] = defaultdict(set)
    states_of: dict[str, set[str]] = defaultdict(set)
    cities_of: dict[str, set[str]] = defaultdict(set)
    for r in con.execute("SELECT person_id, issuer, city, state FROM person_records"):
        if r["issuer"]:
            issuers_of[r["person_id"]].add(core_name(r["issuer"]))
        if r["state"]:
            states_of[r["person_id"]].add(r["state"].strip().upper())
        if r["city"] and len(r["city"].strip()) > 3:
            cities_of[r["person_id"]].add(r["city"].strip())

    apply_party_fixes(con)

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
    print(f"documents: {doc_evidence_pass(con, issuers_of, cities_of, states_of)} name-only leads "
          "upgraded to review from the full case documents")
    if args.fetch_docs:
        decided = load_decisions(con)
        need = []
        for pid, aid in con.execute(
                "SELECT person_id, action_id FROM candidates WHERE status IN ('strong','review') "
                "ORDER BY status, action_id DESC"):
            d = decided.get((pid, aid))
            if (not d or d.get("decision") == "unsure") and aid not in need:
                need.append(aid)
        need += sorted({aid for (_, aid), d in decided.items()
                        if d.get("decision") == "confirmed" and aid not in need})
        # then name-only leads, newest first: the release gave only a name, the
        # complaint or order often gives the person's city and companies
        queued = set(need)
        for (aid,) in con.execute(
                "SELECT c.action_id FROM candidates c JOIN actions a USING (action_id) "
                "WHERE c.status='name_only' AND a.kind IN ('litigation','admin','tx') "
                "GROUP BY c.action_id ORDER BY a.date DESC"):
            if aid not in queued:
                need.append(aid)
                queued.add(aid)
        print(f"documents: {len(need)} actions in the queue; fetched {fetch_docs(con, need)} this run")
    if args.fetch_docs:
        print(f"documents: {doc_evidence_pass(con, issuers_of, cities_of, states_of)} more name-only leads "
              "upgraded after this run's downloads")
    write_queue(con)
    write_label_input(con)
    write_unparsed(con)
    write_followups(con)


GENERIC_ISSUER = {"CAPITAL", "FUND", "PARTNERS", "HOLDINGS", "GROUP", "INVESTMENTS", "VENTURES", "MANAGEMENT",
                  "REAL ESTATE", "PROPERTIES", "EQUITY", "ASSOCIATES", "ENTERPRISES", "INVESTORS"}


def _distinctive_issuer(core: str) -> bool:
    toks = core.split()
    return bool(toks) and core not in GENERIC_ISSUER and (len(toks) >= 2 or len(toks[0]) >= 6)


def _city_near(text: str, surname: str, city: str, window: int = 400) -> bool:
    cpat = re.compile(rf"\b{re.escape(city)}\b", re.I)
    for m in re.finditer(rf"\b{re.escape(surname)}\b", text, re.I):
        if cpat.search(text, max(0, m.start() - window), m.end() + window):
            return True
    return False


def doc_evidence_pass(con, issuers_of, cities_of, states_of) -> int:
    """Look for a second link in the full case documents of name-only leads:
    one of the person's Form D issuers named in the documents, or their city or
    state given near their surname. Leads with such a link go to review."""
    texts: dict[str, str] = defaultdict(str)
    for aid, t in con.execute("SELECT action_id, text FROM doc_texts WHERE text != ''"):
        texts[aid] += " " + t
    cleaned: dict[str, str] = {}
    rows = con.execute("SELECT person_id, action_id, party, evidence FROM candidates "
                       "WHERE status='name_only'").fetchall()
    n = 0
    for pid, aid, party, ev in rows:
        t = texts.get(aid)
        if not t:
            continue
        surname = party.split()[-1]
        if surname.upper() in {"JR", "SR", "II", "III", "IV"} and len(party.split()) > 2:
            surname = party.split()[-2]
        found = []
        near = states_near(t, surname) & states_of[pid]
        if near:
            found.append({"type": "doc_place", "value": sorted(near)})
        if aid not in cleaned:
            cleaned[aid] = f" {clean(t)} "
        iss = sorted(ic for ic in issuers_of[pid] if _distinctive_issuer(ic) and f" {ic} " in cleaned[aid])
        if iss:
            found.append({"type": "doc_issuer", "value": iss[:5]})
        cities = sorted(c for c in cities_of[pid] if _city_near(t, surname, c))
        if cities:
            found.append({"type": "doc_city", "value": cities[:3]})
        if found:
            con.execute("UPDATE candidates SET status='review', evidence=? WHERE person_id=? AND action_id=?",
                        (json.dumps(json.loads(ev) + found), pid, aid))
            n += 1
    con.commit()
    return n


def apply_party_fixes(con) -> None:
    """Names read by review from actions whose respondent line the parser could
    not split (review/party_fixes.jsonl, checked by a second reviewer)."""
    path = REVIEW / "party_fixes.jsonl"
    if not path.exists():
        return
    n = 0
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        for p in d.get("parties", []):
            n += con.execute("INSERT OR IGNORE INTO action_parties VALUES (?,?,?,?)",
                             (d["action_id"], p["name"], int(bool(p.get("is_entity"))), "clean")).rowcount
    con.commit()
    print(f"party fixes: {n} names added")


def write_followups(con) -> None:
    """Other releases in the same case as a confirmed link (same caption, SEC or
    the same state), for review: later releases often carry the outcome, such
    as a judgment, a dismissal or a win at trial."""
    out = REVIEW / "followup_queue.jsonl"
    decided = load_decisions(con)
    fam = lambda k: "sec" if k in ("litigation", "admin") else k
    norm = lambda t: re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()
    by_case: dict[tuple, list] = {}
    for a in con.execute("SELECT action_id, kind, release_no, date, respondents, url FROM actions"):
        by_case.setdefault((fam(a["kind"]), norm(a["respondents"])), []).append(a)
    names = {r[0]: r[1] for r in con.execute("SELECT person_id, name FROM persons")}
    FETCH_BUDGET["left"] += 300
    n = 0
    with out.open("w") as fh:
        for (pid, aid), d in sorted(decided.items()):
            if d.get("decision") != "confirmed" or pid not in names:
                continue
            base = con.execute("SELECT * FROM actions WHERE action_id=?", (aid,)).fetchone()
            if not base or len(norm(base["respondents"])) < 5:
                continue
            for a in by_case.get((fam(base["kind"]), norm(base["respondents"])), []):
                if a["action_id"] == aid or (pid, a["action_id"]) in decided:
                    continue
                text = release_text(con, a["action_id"], a["url"]) or ""
                fh.write(json.dumps({"person_id": pid, "person_name": names[pid], "base_action_id": aid,
                                     "base_date": base["date"], "action_id": a["action_id"], "kind": a["kind"],
                                     "release_no": a["release_no"], "date": a["date"],
                                     "respondents": a["respondents"], "url": a["url"],
                                     "release_start": text[:4000]}) + "\n")
                n += 1
    con.commit()
    print(f"{n} same-case releases for confirmed links, written to {out}")


def write_unparsed(con) -> None:
    """Actions whose respondent line gave no names, for review to read them."""
    out = REVIEW / "unparsed_actions.jsonl"
    FETCH_BUDGET["left"] += 500  # their own allowance: they never reach the candidate loop
    n = 0
    with out.open("w") as fh:
        for a in con.execute("SELECT a.* FROM actions a WHERE NOT EXISTS "
                             "(SELECT 1 FROM action_parties p WHERE p.action_id=a.action_id)").fetchall():
            text = release_text(con, a["action_id"], a["url"])  # fetched once, within the budget
            rel = (text,) if text else None
            fh.write(json.dumps({"action_id": a["action_id"], "kind": a["kind"], "release_no": a["release_no"],
                                 "date": a["date"], "respondents": a["respondents"], "url": a["url"],
                                 "release_start": (rel[0] if rel else "")[:2500]}) + "\n")
            n += 1
    con.commit()
    print(f"{n} actions with no names read, written to {out}")


def write_queue(con) -> None:
    """Write candidates that still need a decision to review/queue.jsonl.
    Pairs left `unsure` are queued again once the full case documents are stored."""
    REVIEW.mkdir(exist_ok=True)
    decided = load_decisions(con)
    with_docs = {r[0] for r in con.execute("SELECT DISTINCT action_id FROM doc_texts WHERE text != ''")}
    out = REVIEW / "queue.jsonl"
    n = 0
    with out.open("w") as fh:
        for c in con.execute("""
            SELECT c.*, p.name, p.slug, p.places, a.date, a.url, a.respondents, a.kind
            FROM candidates c JOIN persons p USING (person_id) JOIN actions a USING (action_id)
            WHERE c.status IN ('strong', 'review') ORDER BY c.status, a.date DESC"""):
            d = decided.get((c["person_id"], c["action_id"]))
            recheck = bool(d and d.get("decision") == "unsure" and c["action_id"] in with_docs)
            if d and not recheck:
                continue
            issuers = [r[0] for r in con.execute(
                "SELECT DISTINCT issuer FROM person_records WHERE person_id=? LIMIT 20",
                (c["person_id"],))]
            row = con.execute("SELECT text FROM release_texts WHERE action_id=?",
                              (c["action_id"],)).fetchone()
            surname = c["party"].split()[-1]
            hints = person_hints(con, c["person_id"])
            docs = [{"label": lbl, "url": u, "excerpts": focused_excerpts(t, surname, hints)}
                    for u, lbl, t in con.execute(
                        "SELECT url, label, text FROM doc_texts WHERE action_id=? AND text != ''", (c["action_id"],))]
            fh.write(json.dumps({
                "person_id": c["person_id"], "action_id": c["action_id"],
                "release_excerpt": excerpt(row[0], surname) if row else [],
                "documents": [x for x in docs if x["excerpts"]],
                "recheck": recheck,
                "status": c["status"], "evidence": json.loads(c["evidence"]),
                "person_name": c["name"], "person_places": json.loads(c["places"]),
                "person_issuers": issuers, "action_date": c["date"],
                "action_kind": c["kind"], "action_respondents": c["respondents"],
                "action_url": c["url"],
            }) + "\n")
            n += 1
    print(f"{n} candidates waiting for review in {out}")


def write_label_input(con) -> None:
    """Text of every action with a confirmed link, for labelling its type and outcome."""
    confirmed = {aid for (_, aid), d in load_decisions(con).items() if d.get("decision") == "confirmed"}
    out = REVIEW / "actions_text.jsonl"
    with out.open("w") as fh:
        for aid in sorted(confirmed):
            a = con.execute("SELECT * FROM actions WHERE action_id=?", (aid,)).fetchone()
            if not a:
                continue
            rel = con.execute("SELECT text FROM release_texts WHERE action_id=?", (aid,)).fetchone()
            docs = [{"label": lbl, "url": u, "start": t[:6000], "end": t[-4000:] if len(t) > 10000 else ""}
                    for u, lbl, t in con.execute(
                        "SELECT url, label, text FROM doc_texts WHERE action_id=? AND text != ''", (aid,))]
            fh.write(json.dumps({"action_id": aid, "kind": a["kind"], "release_no": a["release_no"],
                                 "date": a["date"], "respondents": a["respondents"], "url": a["url"],
                                 "release_text": (rel[0] if rel else "")[:9000], "documents": docs}) + "\n")
    print(f"{len(confirmed)} confirmed actions written to {out}")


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
