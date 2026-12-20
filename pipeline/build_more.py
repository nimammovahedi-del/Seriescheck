"""Static data and pages added on top of build_site: a page for every person and
every company (drawn in the browser from bucketed JSON files), per-person RSS
for people with a reviewed action, list pages, and the watch list page.

Everything here is a static file. Nothing runs on a server.
"""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from html import escape
from urllib.parse import quote

from .common import DIST, SITE_NAME, SITE_URL
from . import build_site as B

# Target size of one bucket file before compression. Brotli shrinks these about 6x.
BUCKET_BYTES = 450_000
US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
    "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan",
    "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "PR": "Puerto Rico",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
    "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin",
    "WY": "Wyoming",
}


# ------------------------------------------------------------------ verdicts

def verdict(acts: list[dict]) -> str:
    """One line on a person's reviewed actions, for search results and lists.
    Describes records, never conduct."""
    if not acts:
        return ""
    n = len(acts)
    latest = acts[-1]
    parts = [f"{n} reviewed enforcement action{'s' if n != 1 else ''}", f"latest {latest['date'][:4]}"]
    lab = latest.get("label") or {}
    if lab.get("type") == "dismissal_or_win" or lab.get("outcome") == "dismissed":
        parts.append("won by the defendant or dismissed")
    elif lab.get("type") and lab.get("type") != "other":
        parts.append(B.TYPE_LABELS.get(lab["type"], "").lower())
    if B.anchor_action(acts) is None:
        parts.append("no substantive action counted")
    if any((a.get("label") or {}).get("rule_506d_type") for a in acts):
        parts.append("includes a 506(d)-type event")
    return " · ".join(p for p in parts if p)


def _int(v) -> int | str:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return ""


def bucket_of(key: str, n: int) -> int:
    """Same rule as person.js: the first 8 hex digits of a person id, or a CIK, modulo n."""
    return (int(key[:8], 16) if not key.isdigit() else int(key)) % n


def _write_buckets(folder, items: dict[str, str], n: int) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    groups: dict[int, list[str]] = defaultdict(list)
    for key, js in items.items():
        groups[bucket_of(key, n)].append(f'"{key}":{js}')
    for b in range(n):
        (folder / f"{b}.json").write_text("{" + ",".join(groups.get(b, [])) + "}")
    (folder / "meta.json").write_text(json.dumps({"n": n, "built": date.today().isoformat()}))


# ------------------------------------------------------------------ people

def person_buckets(persons, records, confirmed, offering, with_pages) -> int:
    """/d/<b>.json: every person, with every filing that names them."""
    items = {}
    for pid, p in persons.items():
        acts = confirmed.get(pid, [])
        recs = [[r["filing_date"], int(r["cik"]) if (r["cik"] or "").isdigit() else 0, r["issuer"] or "",
                 r["accessionnumber"], r["roles"] or "", r.get("form") or "D",
                 _int(offering.get(r["accessionnumber"], {}).get("totalofferingamount")),
                 _int(offering.get(r["accessionnumber"], {}).get("totalamountsold"))]
                for r in sorted(records.get(pid, []), key=lambda x: x["filing_date"], reverse=True)]
        items[pid] = json.dumps([p["name"], json.loads(p["places"])[:4], p["slug"] if pid in with_pages else "",
                                 len(acts), verdict(acts), recs], separators=(",", ":"))
    total = sum(len(v) for v in items.values())
    n = max(16, math.ceil(total / BUCKET_BYTES))
    _write_buckets(DIST / "d", items, n)
    print(f"person buckets: {len(items)} people, {total / 1e6:.0f} MB in {n} files")
    return n + 1


# ------------------------------------------------------------------ companies

def company_buckets(con, persons, records, confirmed, offering, recipients, rec_actions, with_pages) -> int:
    """/c/<b>.json: every issuer CIK with its filings, the people named and who was paid to sell."""
    filings: dict[str, dict[str, list]] = defaultdict(dict)
    info: dict[str, list] = {}
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    queries = [
        ("D", "issuers", """SELECT i.cik, i.entityname, i.city, i.stateorcountry, s.filing_date, s.accessionnumber
            FROM issuers i JOIN submission s ON s.accessionnumber = i.accessionnumber"""),
        ("C", "cf_issuer", """SELECT s.cik, i.nameofissuer, i.city, i.stateorcountry, s.filing_date, s.accession_number
            FROM cf_issuer i JOIN cf_submission s ON s.accession_number = i.accession_number
            WHERE s.submission_type IN ('C', 'C/A')"""),
        ("A", "ra_issuer", """SELECT s.issuercik, i.issuername, a.city, a.stateorcountry, s.filing_date, s.accession_number
            FROM ra_issuer i JOIN ra_submission s ON s.accession_number = i.accession_number
            LEFT JOIN ra_address a ON a.accession_number = i.accession_number
            WHERE s.submissiontype LIKE '1-A%'"""),
    ]
    for form, table, sql in queries:
        if table not in have:
            continue
        for cik, name, city, state, fdate, acc in con.execute(sql):
            if not cik or not (name or "").strip() or not str(cik).strip().isdigit():
                continue
            key = str(int(cik))
            d = B.iso(fdate or "")
            o = offering.get(acc, {})
            filings[key][acc] = [d, acc, form, _int(o.get("totalofferingamount")), _int(o.get("totalamountsold")),
                                 B.exemptions(o.get("federalexemptions_items_list")), o.get("industrygrouptype") or ""]
            place = ", ".join(x for x in (B._none(city), B._none(state)) if x)
            if key not in info or d >= info[key][0]:
                info[key] = [d, name.strip(), place]
    people: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for pid, recs in records.items():
        for r in recs:
            if (r["cik"] or "").isdigit():
                for role in (r["roles"] or "").split(","):
                    people[str(int(r["cik"]))][pid].add(role.strip())
    items = {}
    for key, fl in filings.items():
        rows = sorted(fl.values(), key=lambda x: x[0], reverse=True)
        ppl = []
        for pid, roles in people.get(key, {}).items():
            p = persons.get(pid)
            if not p:
                continue
            acts = confirmed.get(pid, [])
            ppl.append([pid, p["name"], ", ".join(sorted(r for r in roles if r)), len(acts), verdict(acts),
                        p["slug"] if pid in with_pages else "", p["n_issuers"]])
        ppl.sort(key=lambda x: (-x[3], -x[6], x[1]))
        agg: dict[str, list] = {}
        for acc in fl:
            for x in recipients.get(acc, []):
                k = x["crd"] or x["name"].upper()
                e = agg.setdefault(k, [x["name"], x["crd"], x["bd"], x["bd_crd"], 0,
                                       len(rec_actions.get(B.recipient_key(x["name"], x["crd"]), []))])
                e[4] += 1
        recs = sorted(agg.values(), key=lambda e: (-e[5], -e[4], e[0]))[:60]
        items[key] = json.dumps([info[key][1], info[key][2], rows, ppl, recs], separators=(",", ":"))
    total = sum(len(v) for v in items.values())
    n = max(16, math.ceil(total / BUCKET_BYTES))
    _write_buckets(DIST / "c", items, n)
    print(f"company buckets: {len(items)} issuers, {total / 1e6:.0f} MB in {n} files")
    return n + 1


# ------------------------------------------------------------------ shared pages

def shell_pages() -> int:
    """/person/, /company/ and /watching/: one page each, filled in by person.js and watch.js."""
    loading = '<p class="muted" data-loading>Loading the record…</p>'
    pages = {
        "person": ("Person", "/person/", f"""<section class="page-head"><div class="wrap" data-person>
<div class="crumbs"><a href="/">Seriescheck</a> / People</div>{loading}</div></section>
<section class="block" data-person-body hidden></section>
<script src="/person.js" defer></script>""", "Fundraising history of a person named on SEC Form D filings."),
        "company": ("Company check", "/company/", f"""<section class="page-head"><div class="wrap" data-company>
<div class="crumbs"><a href="/">Seriescheck</a> / Companies</div>{loading}</div></section>
<section class="block" data-company-body hidden></section>
<script src="/person.js" defer></script>""", "Everyone named on a company's SEC offering filings, with any reviewed enforcement record."),
        "watching": ("Watching", "/watching/", """<section class="page-head"><div class="wrap">
<div class="crumbs"><a href="/">Seriescheck</a> / Watching</div>
<span class="label">Watch list</span>
<h1 class="h-l" style="margin-top:18px">What you're watching</h1>
<p class="lede">Kept in this browser only, with no account and nothing sent to us. Each weekly update is compared with what you saw last.</p>
<div class="tools no-print"><button class="btn btn-line" type="button" data-export>Export list</button>
<label class="btn btn-line">Import list<input type="file" accept="application/json" data-import hidden></label>
<button class="btn btn-line" type="button" data-seen-all>Mark all as seen</button></div>
</div></section>
<section class="block"><div class="wrap" data-watching aria-live="polite"><p class="muted">Loading…</p></div></section>""",
                     "People and companies you are watching on Seriescheck."),
    }
    for slug, (title, path, body, desc) in pages.items():
        d = DIST / slug
        d.mkdir(parents=True, exist_ok=True)
        html = B.page(f"{title} | {SITE_NAME}", body, description=desc, path=path)
        # One page serves many records, so keep it out of search engines.
        html = html.replace('<meta name="description"', '<meta name="robots" content="noindex"><meta name="description"', 1)
        (d / "index.html").write_text(html)
    return len(pages)


# ------------------------------------------------------------------ per-person RSS

def person_rss(persons, records, confirmed, with_pages) -> int:
    """/rss/p/<slug>.xml for each person with a reviewed action: their newest filings and their actions."""
    out = DIST / "rss" / "p"
    out.mkdir(parents=True, exist_ok=True)
    n = 0
    for pid, acts in confirmed.items():
        p = persons.get(pid)
        if not p or pid not in with_pages:
            continue
        items = []
        for r in sorted(records.get(pid, []), key=lambda x: x["filing_date"], reverse=True)[:20]:
            when = datetime.fromisoformat(r["filing_date"]).strftime("%a, %d %b %Y 00:00:00 +0000")
            link = B.edgar_filing_url(r["cik"], r["accessionnumber"]) if (r["cik"] or "").isdigit() else f"{SITE_URL}/p/{p['slug']}/"
            items.append(f"<item><title>{escape(p['name'])} named on a Form {escape(r.get('form') or 'D')} for {escape(r['issuer'] or 'an issuer')}</title>"
                         f"<link>{escape(link)}</link><guid isPermaLink=\"false\">{escape(r['accessionnumber'] + '|' + pid)}</guid>"
                         f"<pubDate>{when}</pubDate><description>Filed {escape(r['filing_date'])}. Role: {escape(r['roles'] or 'not given')}.</description></item>")
        for a in acts:
            when = datetime.fromisoformat(a["date"][:10]).strftime("%a, %d %b %Y 00:00:00 +0000")
            items.append(f"<item><title>Reviewed enforcement action: {escape(a['release_no'])}</title><link>{escape(a['url'])}</link>"
                         f"<guid isPermaLink=\"false\">{escape(a['action_id'] + '|' + pid)}</guid><pubDate>{when}</pubDate>"
                         f"<description>{escape(B.kind_label(a['kind']))}, {escape(a['date'])}. Linked after two reviews; a link describes records, not conduct.</description></item>")
        (out / f"{p['slug']}.xml").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
            f"<title>{escape(p['name'])} | {SITE_NAME}</title><link>{SITE_URL}/p/{p['slug']}/</link>"
            f"<description>New SEC filings and reviewed enforcement actions for {escape(p['name'])}.</description>"
            f"<language>en-us</language>{''.join(items)}</channel></rss>\n")
        n += 1
    return n


# ------------------------------------------------------------------ list pages

def _person_link(pid, p, with_pages) -> str:
    href = f"/p/{escape(p['slug'])}/" if pid in with_pages else f"/person/?id={pid}"
    return f'<a href="{href}">{escape(p["name"])}</a>'


def _table(head: list[str], rows: list[str], empty: str = "Nothing to list yet.") -> str:
    if not rows:
        return f'<p class="muted">{empty}</p>'
    th = "".join(f"<th>{h}</th>" for h in head)
    return f'<div class="scroll-x"><table class="table"><thead><tr>{th}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'


def _list_page(slug: str, title: str, lede: str, body: str, crumbs: str = "") -> None:
    d = DIST / "lists" / slug if slug else DIST / "lists"
    d.mkdir(parents=True, exist_ok=True)
    head = f"""<section class="page-head"><div class="wrap">
<div class="crumbs"><a href="/">Seriescheck</a> / <a href="/lists/">Lists</a>{crumbs}</div>
<span class="label">List</span>
<h1 class="h-l" style="margin-top:18px">{escape(title)}</h1>
<p class="lede">{lede}</p></div></section>
<section class="block"><div class="wrap">{body}</div></section>"""
    path = f"/lists/{slug}/" if slug else "/lists/"
    (d / "index.html").write_text(B.page(f"{title} | {SITE_NAME}", head, description=lede, path=path))


def list_pages(con, persons, records, confirmed, offering, with_pages, everyone, recipients, rec_actions,
               decisions_all: dict) -> list[str]:
    """Static list pages. Returns their paths for the sitemap."""
    paths = []
    last_day = max((r["filing_date"] for recs in records.values() for r in recs if r["filing_date"]), default="2000-01-01")
    end = date.fromisoformat(last_day)

    # States
    by_state: dict[str, set] = defaultdict(set)
    recent_issuers: dict[str, set] = defaultdict(set)
    three_years = (end - timedelta(days=3 * 365)).isoformat()
    for pid, recs in records.items():
        for r in recs:
            st = (r.get("state") or "").upper()
            if st in US_STATES:
                by_state[st].add(pid)
            if r["filing_date"] >= three_years and r["cik"]:
                recent_issuers[pid].add(r["cik"])
    cards = []
    for st, name in sorted(US_STATES.items(), key=lambda kv: kv[1]):
        pids = by_state.get(st, set())
        flagged = sorted((pid for pid in pids if pid in confirmed), key=lambda pid: persons[pid]["name"])
        active = sorted(pids, key=lambda pid: (-len(recent_issuers.get(pid, ())), persons[pid]["name"]))[:100]
        rows_f = [f"<tr><td>{_person_link(pid, persons[pid], with_pages)}</td><td>{escape(verdict(confirmed[pid]))}</td>"
                  f"<td>{escape('; '.join(json.loads(persons[pid]['places'])[:2]))}</td><td class='num'>{persons[pid]['last_date'][:4]}</td></tr>"
                  for pid in flagged]
        rows_a = [f"<tr><td>{_person_link(pid, persons[pid], with_pages)}</td><td class='num'>{len(recent_issuers.get(pid, ()))}</td>"
                  f"<td class='num'>{persons[pid]['n_issuers']}</td><td>{escape('; '.join(json.loads(persons[pid]['places'])[:2]))}</td></tr>"
                  for pid in active if recent_issuers.get(pid)]
        _list_page(f"states/{st.lower()}", f"People in {name}",
                   f"People named on SEC Form D filings with an address in {name}: {len(pids):,} in all, {len(flagged)} with a reviewed enforcement action.",
                   "<h2>With a reviewed enforcement action</h2>" + _table(["Person", "Record", "Places", "Last filed"], rows_f, "No one in this state has a reviewed action linked yet.")
                   + '<h2 style="margin-top:48px">Most active in the last three years</h2>'
                   + _table(["Person", "Issuers, last 3 years", "Issuers, all years", "Places"], rows_a),
                   ' / <a href="/lists/states/">States</a>')
        paths.append(f"/lists/states/{st.lower()}/")
        cards.append(f'<a class="co{" hot" if flagged else ""}" href="/lists/states/{st.lower()}/"><b>{escape(name)}</b>'
                     f'<span>{len(pids):,} people · {len(flagged)} with a reviewed action</span></a>')
    _list_page("states", "People by state", "Pick a state to see who is named on Form D filings there, flagged people first.",
               f'<div class="cos">{"".join(cards)}</div>')
    paths.append("/lists/states/")

    # Biggest raises after an action
    big = sorted((e for e in everyone if e["raises"]), key=lambda e: -e["sold"])[:150]
    rows = [f"<tr><td>{_person_link(e['pid'], persons[e['pid']], with_pages)}</td><td class='num'>{B.money(str(e['sold'])) or '$0'}</td>"
            f"<td class='num'>{len(e['raises'])}</td><td class='num'>{escape(e['raises'][0]['filed'])}</td>"
            f"<td>{escape(verdict(e['acts']))}</td></tr>" for e in big]
    _list_page("biggest-raises-after-an-action", "Biggest raises after an action",
               "People with a reviewed enforcement action, ranked by the total sold on Form D filings dated after that action. "
               "A raise after an action is not by itself improper.",
               _table(["Person", "Sold after", "Filings after", "First filing after", "Record"], rows))
    paths.append("/lists/biggest-raises-after-an-action/")

    # Repeat raisers
    rep = sorted((pid for pid, s in recent_issuers.items() if len(s) >= 10), key=lambda pid: -len(recent_issuers[pid]))[:500]
    rows = [f"<tr><td>{_person_link(pid, persons[pid], with_pages)}</td><td class='num'>{len(recent_issuers[pid])}</td>"
            f"<td>{escape('; '.join(json.loads(persons[pid]['places'])[:2]))}</td>"
            f"<td>{escape(verdict(confirmed.get(pid, []))) or '<span class=muted>None linked</span>'}</td></tr>" for pid in rep]
    _list_page("repeat-raisers", "Repeat raisers",
               f"People named on filings for 10 or more different issuers since {three_years[:4]}. Fund managers and serial "
               "founders often appear here; high activity is a reason to look closer, not a finding.",
               _table(["Person", "Issuers since " + three_years[:4], "Places", "Reviewed actions"], rows))
    paths.append("/lists/repeat-raisers/")

    # Brokers and finders
    agg: dict[str, dict] = {}
    cik_of = {}
    for recs in records.values():
        for r in recs:
            cik_of[r["accessionnumber"]] = r["cik"]
    for acc, xs in recipients.items():
        for x in xs:
            k = x["crd"] or x["name"].upper()
            e = agg.setdefault(k, {**x, "n": 0, "ciks": set()})
            e["n"] += 1
            if cik_of.get(acc):
                e["ciks"].add(cik_of[acc])
    flagged_r = [e for e in agg.values() if rec_actions.get(B.recipient_key(e["name"], e["crd"]))]
    flagged_r.sort(key=lambda e: -e["n"])
    def rrow(e):
        acts = rec_actions.get(B.recipient_key(e["name"], e["crd"]), [])
        who = escape(e["name"])
        if e["crd"]:
            firm = (e["crd"] == e["bd_crd"]) or B.looks_like_entity(e["name"])
            who = f'<a href="{B.brokercheck(e["crd"], firm)}" rel="noopener">{who}</a> <span class="muted small mono">CRD {escape(e["crd"])}</span>'
        act = ", ".join(f'<a href="{escape(a["url"])}" rel="noopener">{escape(a["release_no"])}</a> ({escape(a["date"][:4])})' for a in acts)
        return f"<tr><td>{who}</td><td>{escape(e['place'])}</td><td class='num'>{e['n']}</td><td class='num'>{len(e['ciks'])}</td><td>{act}</td></tr>"
    top = sorted(agg.values(), key=lambda e: -e["n"])[:150]
    _list_page("brokers-and-finders", "Brokers and finders paid to sell",
               "People and firms named in the sales compensation part of Form D. The first table lists those with a reviewed "
               "SEC action; the second lists the most frequently named. Check any broker on FINRA BrokerCheck.",
               "<h2>With a reviewed enforcement action</h2>" + _table(["Paid to", "Location", "Filings", "Issuers", "Reviewed actions"], [rrow(e) for e in flagged_r])
               + '<h2 style="margin-top:48px">Most often named</h2>' + _table(["Paid to", "Location", "Filings", "Issuers", "Reviewed actions"], [rrow(e) for e in top]))
    paths.append("/lists/brokers-and-finders/")

    # Newest filings naming a flagged person
    since = (end - timedelta(days=60)).isoformat()
    new = []
    for pid in confirmed:
        p = persons.get(pid)
        if not p:
            continue
        for r in records.get(pid, []):
            if r["filing_date"] >= since:
                new.append((r["filing_date"], pid, r))
    new.sort(key=lambda x: (x[0], persons[x[1]]["name"]), reverse=True)
    rows = []
    for d, pid, r in new[:300]:
        o = offering.get(r["accessionnumber"], {})
        iss = escape(r["issuer"] or "")
        if (r["cik"] or "").isdigit():
            iss = f'<a href="/company/?cik={int(r["cik"])}">{iss}</a>'
        rows.append(f"<tr><td class='num'>{escape(d)}</td><td>{_person_link(pid, persons[pid], with_pages)}</td><td>{iss}</td>"
                    f"<td class='num'>{B.money(o.get('totalamountsold')) or '$0'}</td><td>{escape(verdict(confirmed[pid]))}</td></tr>")
    _list_page("new-filings", "New filings by people with a record",
               f"Form D and Form C filings from {since} to {last_day} that name someone with a reviewed enforcement action.",
               _table(["Filed", "Person", "Issuer", "Sold", "Record"], rows, "No new filings in this window."))
    paths.append("/lists/new-filings/")

    # Recently linked
    recent = sorted(((d.get("checked", ""), pid, aid) for (pid, aid), d in decisions_all.items()
                     if d.get("decision") == "confirmed" and pid in persons), reverse=True)[:200]
    acts_by = {(pid, a["action_id"]): a for pid, acts in confirmed.items() for a in acts}
    rows = []
    for checked, pid, aid in recent:
        a = acts_by.get((pid, aid))
        if not a:
            continue
        rows.append(f"<tr><td class='num'>{escape(checked)}</td><td>{_person_link(pid, persons[pid], with_pages)}</td>"
                    f"<td><a href=\"{escape(a['url'])}\" rel=\"noopener\">{escape(a['release_no'])}</a> · {escape(a['date'])}</td>"
                    f"<td>{escape(B.kind_short(a['kind']))}</td></tr>")
    _list_page("recently-linked", "Recently linked", "The newest links between a person and an enforcement action, by the date the second review finished.",
               _table(["Reviewed", "Person", "Action", "Type"], rows))
    paths.append("/lists/recently-linked/")

    # Companies with flagged people
    co: dict[str, dict] = {}
    for pid in confirmed:
        for r in records.get(pid, []):
            if (r["cik"] or "").isdigit():
                e = co.setdefault(str(int(r["cik"])), {"name": r["issuer"] or "", "f": set(), "last": ""})
                e["f"].add(pid)
                e["last"] = max(e["last"], r["filing_date"])
    top = sorted(co.items(), key=lambda kv: (-len(kv[1]["f"]), kv[1]["name"]))[:300]
    rows = [f"<tr><td><a href='/company/?cik={k}'>{escape(e['name'])}</a></td><td class='num'>{len(e['f'])}</td>"
            f"<td>{', '.join(_person_link(pid, persons[pid], with_pages) for pid in sorted(e['f'], key=lambda x: persons[x]['name'])[:4])}"
            f"{' …' if len(e['f']) > 4 else ''}</td><td class='num'>{escape(e['last'][:4])}</td></tr>" for k, e in top]
    _list_page("companies-with-flagged-people", "Companies with flagged people",
               "Issuers whose filings name one or more people with a reviewed enforcement action. Being named on a filing "
               "means holding a role in that offering, nothing more.",
               _table(["Issuer", "Flagged people", "Who", "Last filing"], rows))
    paths.append("/lists/companies-with-flagged-people/")

    # Index
    lists = [
        ("/lists/states/", "People by state", "Who is named on filings in each state, flagged people first."),
        ("/lists/biggest-raises-after-an-action/", "Biggest raises after an action", "Ranked by total sold after a reviewed action."),
        ("/lists/new-filings/", "New filings by people with a record", "The last 60 days of filings."),
        ("/lists/recently-linked/", "Recently linked", "The newest reviewed links."),
        ("/lists/repeat-raisers/", "Repeat raisers", "10 or more issuers in three years."),
        ("/lists/brokers-and-finders/", "Brokers and finders", "Who was paid to sell, and any reviewed action."),
        ("/lists/companies-with-flagged-people/", "Companies with flagged people", "Issuers ranked by flagged people named."),
        ("/feed/", "Raised after an action", "Everyone who raised again, with filters."),
    ]
    _list_page("", "Lists", "Ready-made views of the data, rebuilt every week.",
               '<div class="cos">' + "".join(f'<a class="co" href="{h}"><b>{escape(t)}</b><span>{escape(s)}</span></a>' for h, t, s in lists) + "</div>")
    paths.append("/lists/")
    return paths
