"""Build the static site into dist/.

Every page is written ahead of time. The site has no server code and no
database at runtime: Cloudflare serves the files directly, and requests for
static files are free and unlimited. Search works by loading one small JSON
shard (chosen by the first letters of a surname) in the browser.

Cloudflare's free plan allows 20,000 files per deploy, so person pages are
written for the people most worth a page (those with a confirmed SEC action
first, then the most frequent filers) and everyone else is reachable through
search, which shows their filing history from the shard itself.
"""
from __future__ import annotations

import json
import shutil
from collections import defaultdict
from datetime import date, datetime
from html import escape

from .common import DIST, ROOT, SITE_NAME, clean, db
from .match import load_decisions

MAX_FILES = 19_000          # headroom under Cloudflare's 20,000-file limit
MAX_PERSON_PAGES = 14_000
MIN_ISSUERS_FOR_PAGE = 3
SHARD_MAX_ENTRIES = 3_000
SITE = ROOT / "site"


def edgar_filing_url(cik: str, accession: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/"


def edgar_company_url(cik: str) -> str:
    return f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=D"


def money(v: str | None) -> str:
    if not v:
        return ""
    try:
        n = float(v)
    except ValueError:
        return escape(v)   # "Indefinite"
    if n >= 1e9:
        return f"${n / 1e9:.1f}B"
    if n >= 1e6:
        return f"${n / 1e6:.1f}M"
    if n >= 1e3:
        return f"${n / 1e3:.0f}K"
    return f"${n:,.0f}"


EXEMPTIONS = {"06b": "Rule 506(b)", "06c": "Rule 506(c)", "06": "Rule 506", "04": "Rule 504",
              "3C": "Investment Company Act 3(c)", "4a5": "Section 4(a)(5)"}


def exemptions(v: str | None) -> str:
    """'06b,3C,3C.1' -> 'Rule 506(b), Investment Company Act 3(c)(1)'."""
    if not v:
        return ""
    out: list[str] = []
    for code in v.replace(",", " ").split():
        base, _, sub = code.partition(".")
        label = EXEMPTIONS.get(base, base)
        if sub and base == "3C":
            label = f"Investment Company Act 3(c)({sub})"
        if label not in out:
            out.append(label)
    if any("3(c)(" in x for x in out):
        out = [x for x in out if x != "Investment Company Act 3(c)"]
    return ", ".join(out)


def page(title: str, body: str, *, depth: int, description: str = "") -> str:
    up = "../" * depth
    return f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title>
<meta name="description" content="{escape(description or 'Fundraising history from SEC Form D filings, linked to public SEC enforcement records.')}">
<link rel="stylesheet" href="{up}style.css">
</head><body>
<header class="top"><a class="brand" href="{up}">{SITE_NAME}</a>
<nav><a href="{up}feed/">After an action</a><a href="{up}method/">Method</a></nav></header>
<main>{body}</main>
<footer><p>{SITE_NAME} shows public records from the SEC. A match between a Form D filing
and an SEC action is shown only after a review of the evidence, and it describes records, not
conduct. Most companies that raise money and fail do so for ordinary reasons.
<a href="{up}method/">How matching works</a>.</p></footer>
</body></html>"""


# ------------------------------------------------------------------ data

def load(con):
    offering = {}
    for o in con.execute("""SELECT accessionnumber, totalofferingamount, totalamountsold,
                                   federalexemptions_items_list, industrygrouptype
                            FROM offering"""):
        offering[o[0]] = dict(o)
    decisions = {k: v for k, v in load_decisions().items() if v.get("decision") == "confirmed"}
    actions = {a["action_id"]: dict(a) for a in con.execute("SELECT * FROM actions")}
    confirmed: dict[str, list[dict]] = defaultdict(list)
    for (pid, aid), d in decisions.items():
        if aid in actions:
            confirmed[pid].append({**actions[aid], "decision": d})
    for lst in confirmed.values():
        lst.sort(key=lambda a: a["date"])
    return offering, confirmed


def person_rows(con):
    records: dict[str, list[dict]] = defaultdict(list)
    for r in con.execute("SELECT * FROM person_records ORDER BY filing_date"):
        records[r["person_id"]].append(dict(r))
    persons = {p["person_id"]: dict(p) for p in con.execute("SELECT * FROM persons")}
    return persons, records


# ------------------------------------------------------------------ pages

def filings_table(recs: list[dict], offering: dict, after: str | None, depth: int) -> str:
    rows = []
    for r in sorted(recs, key=lambda x: x["filing_date"], reverse=True):
        o = offering.get(r["accessionnumber"], {})
        flag = ""
        if after and r["filing_date"] > after:
            flag = ' <span class="tag">after an SEC action</span>'
        issuer = escape(r["issuer"] or "Unknown issuer")
        if r["cik"]:
            issuer = f'<a href="{"../" * depth}i/{int(r["cik"])}/">{issuer}</a>'
        link = edgar_filing_url(r["cik"], r["accessionnumber"]) if r["cik"] else ""
        source = f'<a href="{link}">Filing</a>' if link else ""
        rows.append(
            f"<tr><td>{escape(r['filing_date'])}</td><td>{issuer}{flag}</td>"
            f"<td>{escape(r['roles'] or '')}</td>"
            f"<td>{money(o.get('totalofferingamount'))}</td><td>{money(o.get('totalamountsold'))}</td>"
            f"<td>{escape(exemptions(o.get('federalexemptions_items_list')))}</td>"
            f"<td>{source}</td></tr>")
    return ("<table><thead><tr><th>Filed</th><th>Issuer</th><th>Role</th><th>Offering</th>"
            "<th>Sold</th><th>Exemption</th><th>Source</th></tr></thead><tbody>"
            + "".join(rows) + "</tbody></table>")


def actions_block(acts: list[dict]) -> str:
    if not acts:
        return ('<p class="muted">No reviewed SEC action is linked to this person. That is not '
                'a clean bill of health: state regulators and courts are not checked yet.</p>')
    items = []
    for a in acts:
        d = a["decision"]
        kind = "Litigation release" if a["kind"] == "litigation" else "Administrative proceeding"
        items.append(
            f'<li><strong>{escape(a["date"])}</strong> {kind} {escape(a["release_no"])}: '
            f'{escape(a["respondents"])}. <a href="{escape(a["url"])}">Read the SEC record</a>'
            f'<div class="why">Why we think this is the same person: {escape(d.get("reason", ""))}</div></li>')
    return "<ul class='actions'>" + "".join(items) + "</ul>"


def person_page(p: dict, recs: list[dict], acts: list[dict], offering: dict) -> str:
    first_action = acts[0]["date"] if acts else None
    places = ", ".join(json.loads(p["places"])[:4])
    n_after = sum(1 for r in recs if first_action and r["filing_date"] > first_action)
    summary = (f"Named on {p['n_filings']} Form D filing{'s' if p['n_filings'] != 1 else ''} "
               f"for {p['n_issuers']} issuer{'s' if p['n_issuers'] != 1 else ''}, "
               f"{p['first_date'][:4]} to {p['last_date'][:4]}.")
    after = ""
    if n_after:
        after = (f'<p class="notice">{n_after} of these filings came after the first SEC action '
                 f'listed below. This is a timeline from public records. Whether any rule applied '
                 f'depends on the type of action and its date; see the <a href="../../method/">method</a>.</p>')
    body = f"""<h1>{escape(p['name'])}</h1>
<p class="lede">{escape(summary)}{' Addresses given: ' + escape(places) + '.' if places else ''}</p>
{after}
<h2>SEC actions</h2>{actions_block(acts)}
<h2>Form D filings that name this person</h2>
{filings_table(recs, offering, first_action, 2)}
<p class="muted">Form D is filed by the company, not by the person, and is not checked by the
SEC. Names and addresses are as the filer typed them. Records were grouped into this person
because the names agree and they share an issuer, a street address, or a city and middle
initial. <a href="../../method/">More on matching</a>.</p>"""
    return page(f"{p['name']} | {SITE_NAME}", body, depth=2,
                description=f"{p['name']}: {summary}")


def issuer_page(cik: str, name: str, people: list[tuple[dict, bool]]) -> str:
    rows = "".join(
        f"<li><a href='../../p/{escape(p['slug'])}/'>{escape(p['name'])}</a>"
        f"{' <span class=tag>reviewed SEC action</span>' if flagged else ''}</li>"
        for p, flagged in sorted(people, key=lambda x: (not x[1], x[0]["name"])))
    body = f"""<h1>{escape(name)}</h1>
<p class="lede">CIK {int(cik)}. <a href="{edgar_company_url(cik)}">All Form D filings on EDGAR</a>.</p>
<h2>People named on its filings who have a page here</h2><ul>{rows}</ul>"""
    return page(f"{name} | {SITE_NAME}", body, depth=2)


def feed_page(entries: list[dict]) -> str:
    items = "".join(
        f"<tr><td>{escape(e['filed'])}</td><td><a href='../p/{escape(e['slug'])}/'>{escape(e['name'])}</a></td>"
        f"<td>{escape(e['issuer'])}</td><td>{escape(e['action_date'])}</td><td>{e['gap']}</td>"
        f"<td><a href='{escape(e['action_url'])}'>{escape(e['action_no'])}</a></td></tr>"
        for e in entries[:500])
    body = f"""<h1>Raised after an SEC action</h1>
<p class="lede">Form D filings naming a person after a reviewed SEC action that names the same
person. A filing after an action is not by itself improper. Rule 506(d) bars some offerings
for a period after certain orders and judgments, and whether it applies depends on the action.</p>
<table><thead><tr><th>Filed</th><th>Person</th><th>Issuer</th><th>SEC action</th><th>Years later</th><th>Record</th></tr></thead>
<tbody>{items or '<tr><td colspan=6>No reviewed matches yet.</td></tr>'}</tbody></table>"""
    return page(f"Raised after an SEC action | {SITE_NAME}", body, depth=1)


# ------------------------------------------------------------------ search

def shard_entries(persons, records, slugs_with_pages, confirmed):
    for pid, p in persons.items():
        recs = records.get(pid, [])
        issuers = []
        seen = set()
        for r in sorted(recs, key=lambda x: x["filing_date"], reverse=True):
            if r["cik"] and r["cik"] not in seen:
                seen.add(r["cik"])
                issuers.append([r["issuer"], int(r["cik"]), r["filing_date"][:4]])
            if len(issuers) == 5:
                break
        yield p["name_key"].split("|")[0], [
            p["name"], json.loads(p["places"])[:2], p["n_filings"], p["n_issuers"],
            p["first_date"][:4], p["last_date"][:4],
            p["slug"] if pid in slugs_with_pages else "", issuers, len(confirmed.get(pid, [])),
        ]


def write_shards(entries) -> int:
    by_surname: dict[str, list] = defaultdict(list)
    for surname, e in entries:
        by_surname[surname].append(e)
    shards: dict[str, list] = {}

    def split(prefix: str, names: list[str]) -> None:
        total = sum(len(by_surname[n]) for n in names)
        if total <= SHARD_MAX_ENTRIES or all(len(n) <= len(prefix) for n in names):
            shards[prefix or "_"] = [e for n in names for e in by_surname[n]]
            return
        groups: dict[str, list[str]] = defaultdict(list)
        for n in names:
            groups[n[: len(prefix) + 1]].append(n)
        for sub, ns in groups.items():
            split(sub, ns)

    split("", sorted(by_surname))
    out = DIST / "search"
    out.mkdir(parents=True, exist_ok=True)
    for prefix, items in shards.items():
        (out / f"{prefix}.json").write_text(json.dumps(items, separators=(",", ":")))
    (out / "index.json").write_text(json.dumps(sorted(shards), separators=(",", ":")))
    return len(shards) + 1


# ------------------------------------------------------------------ main

def main() -> None:
    con = db()
    offering, confirmed = load(con)
    persons, records = person_rows(con)

    if DIST.exists():
        shutil.rmtree(DIST)
    shutil.copytree(SITE, DIST, dirs_exist_ok=True)
    files = sum(1 for p in SITE.rglob("*") if p.is_file())

    ranked = sorted(
        (pid for pid, p in persons.items() if pid in confirmed or p["n_issuers"] >= MIN_ISSUERS_FOR_PAGE),
        key=lambda pid: (pid not in confirmed, -persons[pid]["n_issuers"], persons[pid]["name"]))
    with_pages = set(ranked[:MAX_PERSON_PAGES])

    issuers: dict[str, dict] = {}
    for pid in with_pages:
        p = persons[pid]
        d = DIST / "p" / p["slug"]
        d.mkdir(parents=True)
        (d / "index.html").write_text(person_page(p, records[pid], confirmed.get(pid, []), offering))
        files += 1
        for r in records[pid]:
            if r["cik"]:
                entry = issuers.setdefault(r["cik"], {"name": r["issuer"], "people": {}})
                entry["people"][pid] = (p, pid in confirmed)

    files += write_shards(shard_entries(persons, records, with_pages, confirmed))

    budget = MAX_FILES - files - 10
    ranked_issuers = sorted(issuers.items(), key=lambda kv: (
        not any(f for _, f in kv[1]["people"].values()), -len(kv[1]["people"])))
    for cik, info in ranked_issuers[:max(budget, 0)]:
        d = DIST / "i" / str(int(cik))
        d.mkdir(parents=True)
        (d / "index.html").write_text(issuer_page(cik, info["name"], list(info["people"].values())))
        files += 1

    feed = []
    for pid, acts in confirmed.items():
        p = persons.get(pid)
        if not p:
            continue
        first = acts[0]
        for r in records[pid]:
            if r["filing_date"] > first["date"]:
                gap = (datetime.fromisoformat(r["filing_date"]) - datetime.fromisoformat(first["date"])).days / 365.25
                feed.append({"filed": r["filing_date"], "slug": p["slug"], "name": p["name"], "gap": f"{gap:.1f}",
                             "issuer": r["issuer"] or "", "action_date": first["date"],
                             "action_url": first["url"], "action_no": first["release_no"]})
    feed.sort(key=lambda e: e["filed"], reverse=True)
    (DIST / "feed").mkdir()
    (DIST / "feed" / "index.html").write_text(feed_page(feed))

    stats = {
        "people": len(persons), "person_pages": len(with_pages),
        "issuer_pages": min(len(issuers), max(budget, 0)),
        "reviewed_matches": sum(len(v) for v in confirmed.values()),
        "filings": con.execute("SELECT COUNT(*) FROM submission").fetchone()[0],
        "quarters": list(con.execute("SELECT MIN(quarter), MAX(quarter) FROM submission").fetchone()),
        "built": date.today().isoformat(),
    }
    (DIST / "stats.json").write_text(json.dumps(stats))
    index_html = (SITE / "index.html").read_text()
    if index_html:
        (DIST / "index.html").write_text(index_html.replace("{{STATS}}", escape(
            f"{stats['people']:,} people across {stats['filings']:,} Form D filings. "
            f"{stats['reviewed_matches']:,} reviewed links to SEC actions. Updated {stats['built']}.")))
    files += 3
    total = sum(1 for p in DIST.rglob("*") if p.is_file())
    print(json.dumps({**stats, "files": total}))
    if total > 20_000:
        raise SystemExit(f"{total} files is over Cloudflare's free-plan limit of 20,000")


if __name__ == "__main__":
    main()
