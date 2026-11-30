"""Find SEC actions that may name a broker or finder paid to sell a Form D offering.

Form D's "sales compensation" section names the firms and people paid to sell
an offering, often with a CRD number (FINRA's registration ID). This step looks
for the same names among the parties to SEC actions:

  firm         the party's core name (legal suffixes removed) is exactly the
               recipient's core name, and that name is distinctive (two or
               more words, or one word of six letters or more)
  individual   same first and last name, no conflicting middle initial, and
               the release places the person in a state where the recipient
               is based

Large broker-dealers are named in dozens or hundreds of SEC actions; a firm
matched to more than MAX_FIRM_ACTIONS actions is left out, since a reader is
better served by its BrokerCheck record (linked on every page).

Like person matches, nothing is published until a pair is confirmed in
review/recipient_decisions.jsonl. The queue is written to
review/recipient_queue.jsonl.

Usage:
    python -m pipeline.match_recipients
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict

from .common import REVIEW, clean, db, looks_like_entity, name_tokens
from .match import FETCH_BUDGET, core_name, excerpt, focused_excerpts, party_key, release_text, states_near

GENERIC = {"CAPITAL", "SECURITIES", "FINANCIAL", "PARTNERS", "GROUP", "INVESTMENTS", "INVESTMENT",
           "ADVISORS", "ADVISERS", "MARKETS", "HOLDINGS", "MANAGEMENT", "BROKERAGE", "WEALTH",
           "AMERICAN", "FIRST", "NATIONAL", "GLOBAL", "INTERNATIONAL", "UNITED", "EQUITY", "FUND", "FUNDS"}


def _none(v) -> str:
    v = (v or "").strip()
    return "" if v.lower() in ("", "none", "n/a", "na", "0", "-") else v


def recipient_key(name: str, crd: str) -> str:
    crd = (crd or "").strip().lstrip("0")
    return f"crd:{crd}" if crd else f"name:{clean(name)}"


def norm_key(key: str) -> str:
    """Filings write the same CRD with and without leading zeros."""
    return "crd:" + key[4:].lstrip("0") if key.startswith("crd:") else key


def distinctive(core: str) -> bool:
    toks = core.split()
    rest = [t for t in toks if t not in GENERIC]
    return bool(rest) and (len(toks) >= 2 or len(toks[0]) >= 6) and any(len(t) >= 3 for t in rest)


def load_recipient_decisions() -> dict[tuple[str, str], dict]:
    path = REVIEW / "recipient_decisions.jsonl"
    out: dict[tuple[str, str], dict] = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                d = json.loads(line)
                out[(norm_key(d["recipient_key"]), d["action_id"])] = d
    return out


MAX_FIRM_ACTIONS = 5


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch-texts", type=int, default=0, metavar="N",
                    help="fetch up to N release texts for firm candidates (needs sec.gov access)")
    args = ap.parse_args(argv)
    FETCH_BUDGET["left"] = args.fetch_texts
    con = db()
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='recipients'").fetchone():
        print("no recipients table")
        return
    recips: dict[str, dict] = {}
    for r in con.execute("""SELECT r.accessionnumber, r.recipientname, r.recipientcrdnumber, r.associatedbdname,
                                   r.associatedbdcrdnumber, r.city, r.stateorcountry, i.entityname
                            FROM recipients r LEFT JOIN issuers i ON i.accessionnumber = r.accessionnumber
                                 AND i.is_primaryissuer_flag = 'YES'"""):
        name = _none(r["recipientname"])
        if not name:
            continue
        crd = _none(r["recipientcrdnumber"]).lstrip("0")
        key = recipient_key(name, crd)
        e = recips.setdefault(key, {"key": key, "name": name, "crd": crd, "bd": _none(r["associatedbdname"]),
                                    "firm": looks_like_entity(name) or (crd and crd == _none(r["associatedbdcrdnumber"]).lstrip("0")),
                                    "places": set(), "states": set(), "issuers": set(), "n": 0})
        e["n"] += 1
        if _none(r["city"]):
            e["places"].add(f"{r['city'].strip().title()}, {_none(r['stateorcountry'])}")
        if _none(r["stateorcountry"]):
            e["states"].add(r["stateorcountry"].strip().upper())
        if r["entityname"] and len(e["issuers"]) < 12:
            e["issuers"].add(r["entityname"])
    firms_by_core: dict[str, list[dict]] = defaultdict(list)
    people_by_key: dict[str, list[dict]] = defaultdict(list)
    for e in recips.values():
        if e["firm"]:
            core = core_name(e["name"])
            if core and distinctive(core):
                firms_by_core[core].append(e)
        else:
            pk = party_key(e["name"])
            if pk:
                e["mi"] = pk[1]
                people_by_key[pk[0]].append(e)
    print(f"{len(recips)} brokers and finders: {sum(map(len, firms_by_core.values()))} firms with distinctive names, "
          f"{sum(map(len, people_by_key.values()))} individuals")

    texts = {r[0]: r[1] for r in con.execute("SELECT action_id, text FROM release_texts")}
    actions = {a["action_id"]: dict(a) for a in con.execute("SELECT * FROM actions")}
    cands = []
    for p in con.execute("SELECT * FROM action_parties"):
        if p["is_entity"]:
            for e in firms_by_core.get(core_name(p["party"]), []):
                cands.append((e, p["action_id"], p["party"], "firm"))
        else:
            pk = party_key(p["party"])
            if not pk:
                continue
            for e in people_by_key.get(pk[0], []):
                if pk[1] and e.get("mi") and pk[1] != e["mi"]:
                    continue
                text = texts.get(p["action_id"], "")
                near = states_near(text, pk[0].split("|")[0]) if text else set()
                if near & e["states"]:
                    cands.append((e, p["action_id"], p["party"], "individual"))

    per_firm = Counter(e["key"] for e, _, _, kind in cands if kind == "firm")
    cands = [c for c in cands if c[3] != "firm" or per_firm[c[0]["key"]] <= MAX_FIRM_ACTIONS]
    print(f"{len(cands)} candidates after leaving out {sum(1 for k, v in per_firm.items() if v > MAX_FIRM_ACTIONS)} "
          f"large firms named in more than {MAX_FIRM_ACTIONS} actions")
    for e, aid, _, kind in cands:
        if kind == "firm" and aid not in texts and aid in actions:
            t = release_text(con, aid, actions[aid]["url"])
            if t:
                texts[aid] = t
    con.commit()
    decided = load_recipient_decisions()
    REVIEW.mkdir(exist_ok=True)
    out = REVIEW / "recipient_queue.jsonl"
    n = 0
    seen = set()
    with out.open("w") as fh:
        for e, aid, party, kind in cands:
            if (e["key"], aid) in seen or (e["key"], aid) in decided:
                continue
            seen.add((e["key"], aid))
            a = actions.get(aid)
            if not a:
                continue
            surname = name_tokens(party)[-1] if kind == "individual" else core_name(party).split()[0]
            text = texts.get(aid, "")
            hints = [core_name(i) for i in e["issuers"]] + [pl.split(",")[0] for pl in e["places"]]
            docs = [{"label": lbl, "url": u, "excerpts": focused_excerpts(t, surname, hints, limit=2)}
                    for u, lbl, t in con.execute(
                        "SELECT url, label, text FROM doc_texts WHERE action_id=? AND text != ''", (aid,))]
            fh.write(json.dumps({
                "recipient_key": e["key"], "action_id": aid, "match_kind": kind, "action_party": party,
                "recipient_name": e["name"], "recipient_crd": e["crd"], "recipient_bd": e["bd"],
                "recipient_places": sorted(e["places"])[:6], "paid_on_issuers": sorted(e["issuers"])[:12],
                "action_date": a["date"], "action_kind": a["kind"], "action_respondents": a["respondents"],
                "action_url": a["url"], "release_excerpt": excerpt(text, surname) if text else [],
                "documents": [d for d in docs if d["excerpts"]],
            }) + "\n")
            n += 1
    print(f"{n} broker/finder candidates waiting for review in {out}")


if __name__ == "__main__":
    main()
