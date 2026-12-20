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

import functools
import hashlib
import json
import csv
import math
import re
import shutil
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from html import escape
from urllib.parse import quote

from .common import DIST, ROOT, SITE_NAME, SITE_URL, db, looks_like_entity
from .fetch_actions import split_parties
from .match import core_name, issuer_overlap, load_decisions
from .match_recipients import load_recipient_decisions, recipient_key
from .resolve import iso

MAX_FILES = 19_000          # headroom under Cloudflare's 20,000-file limit
MAX_PERSON_PAGES = 14_000
MIN_ISSUERS_FOR_PAGE = 3
SHARD_MAX_ENTRIES = 3_000
CO_SHARD_MAX = 4_000
SITE = ROOT / "site"


# ------------------------------------------------------------------ helpers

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


EXEMPTIONS = {
    "REGCF": "Regulation Crowdfunding","06b": "Rule 506(b)", "06c": "Rule 506(c)", "06": "Rule 506", "04": "Rule 504",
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


def kind_label(kind: str) -> str:
    return {"litigation": "Litigation release", "admin": "Administrative proceeding",
            "tx": "Texas State Securities Board order",
            "ca": "California DFPI action (monthly summary)"}.get(kind, kind)


def kind_short(kind: str) -> str:
    return {"litigation": "court case", "admin": "SEC order", "tx": "Texas order", "ca": "California order"}.get(kind, kind)


TYPE_LABELS = {
    "civil_complaint": "Lawsuit filed", "court_judgment": "Court judgment", "cease_and_desist": "Cease-and-desist order",
    "bar_or_suspension": "Industry bar or suspension", "trading_suspension": "Trading suspension",
    "stop_order": "Stop order", "dismissal_or_win": "Dismissed or won by defendant",
    "criminal_parallel": "Parallel criminal case", "other": "Other",
}
OUTCOME_LABELS = {"alleged": "Allegations, not resolved in this release", "settled": "Settled",
                  "judgment_contested": "Decided after contest or default", "dismissed": "Dismissed", "other": ""}
RELIEF_LABELS = {
    "injunction": "Injunction", "cease_and_desist": "Cease-and-desist", "industry_bar": "Industry bar",
    "penny_stock_bar": "Penny stock bar", "officer_director_bar": "Officer and director bar",
    "disgorgement": "Disgorgement", "civil_penalty": "Civil penalty", "conduct_based_injunction": "Conduct-based injunction",
    "asset_freeze": "Asset freeze", "suspension_102e": "Rule 102(e) suspension",
}


def load_labels() -> dict[str, dict]:
    """Action type and outcome labels (review/action_labels.jsonl), checked twice like links."""
    path = ROOT / "review" / "action_labels.jsonl"
    out = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                d = json.loads(line)
                out[d["action_id"]] = d
    return out


def label_html(a: dict) -> str:
    lab = a.get("label")
    if not lab:
        return ""
    chips = [TYPE_LABELS.get(lab.get("type"), "")]
    chips.append(OUTCOME_LABELS.get(lab.get("outcome"), ""))
    chips += [RELIEF_LABELS.get(r, "") for r in lab.get("relief") or []]
    chips_html = "".join(f"<i>{escape(c)}</i>" for c in chips if c)
    flag = ""
    if lab.get("rule_506d_type"):
        flag = (f'<div class="r506"><span class="flag">Rule 506(d)-type event in this action</span> {escape(lab.get("rule_506d_note", ""))}'
                f'<div class="muted small">An event of a kind listed in the bad actor rule, for at least one party named above, '
                f'not necessarily this person. Whether it disqualified any offering depends on whom it covers, its date, its '
                f'terms and the person\'s role; we don\'t decide that.</div></div>')
    summary = f'<p class="sum">{escape(lab["summary"])}</p>' if lab.get("summary") else ""
    return f'<div class="chips lab">{chips_html}</div>{summary}{flag}'


# ------------------------------------------------------------------ shell

@functools.lru_cache(maxsize=1)
def _asset_version() -> str:
    """Short hash of the CSS and JS, appended to their URLs so a browser that
    cached an older stylesheet always fetches the new one after a deploy."""
    h = hashlib.sha1()
    for name in ("style.css", "app.js", "search.js", "after.js", "person.js", "watch.js"):
        f = SITE / name
        if f.exists():
            h.update(f.read_bytes())
    return h.hexdigest()[:10]


def bust(html: str) -> str:
    v = _asset_version()
    for name in ("style.css", "app.js", "search.js", "after.js", "person.js", "watch.js"):
        html = html.replace(f'"/{name}"', f'"/{name}?v={v}"')
    return html


MARK = '<svg viewBox="0 0 32 32" width="26" height="26" aria-hidden="true"><polygon points="6.47,9.5 16,15 16,26 6.47,20.5" fill="currentColor"/><polygon points="25.53,9.5 16,15 16,26 25.53,20.5" fill="#6a7681"/><polygon points="16,4 25.53,9.5 16,15 6.47,9.5" fill="#1e6ef3"/><path d="M-3.2 0.2 L-0.6 2.8 L3.6 -2.6" transform="matrix(0.8660,0.5,-0.8660,0.5,16,9.5)" fill="none" stroke="#fff" stroke-width="1.9" stroke-linecap="square" stroke-linejoin="miter"/></svg>'

NAV = f"""<nav class="nav" aria-label="Main">
  <a class="brand" href="/">{MARK}<span>{SITE_NAME}</span></a>
  <a class="link hide-s" href="/#why">Why verify</a>
  <a class="link hide-s" href="/feed/">After an action</a>
  <a class="link hide-s" href="/lists/">Lists</a>
  <a class="link" href="/method/">Method</a>
  <button class="theme" type="button" data-theme-toggle aria-label="Switch between light and dark mode">
    <svg class="sun" viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><rect x="6.5" y="6.5" width="7" height="7" fill="currentColor"/><path d="M10 1v3M10 16v3M1 10h3M16 10h3M3.6 3.6l2.1 2.1M14.3 14.3l2.1 2.1M3.6 16.4l2.1-2.1M14.3 5.7l2.1-2.1" stroke="currentColor" stroke-width="1.6"/></svg>
    <svg class="moon" viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><path d="M15.5 12.8A7 7 0 0 1 7.2 4.5 7 7 0 1 0 15.5 12.8Z" fill="currentColor"/></svg>
  </button>
  <a class="btn btn-blue" href="/#top">Search</a>
</nav>"""

CONTACT = "contactunvault@gmail.com"  # public corrections address (Nima, 2026-12-08)

FOOTER = f"""<footer>
  <div class="wrap foot">
    <div><p>{SITE_NAME} links people named in SEC Form D fundraising notices to public SEC enforcement
    records. A link is shown only after two reviews of the evidence, and it describes records, not conduct.
    Most companies that raise money and fail do so for ordinary reasons. {SITE_NAME} is independent and
    not affiliated with the SEC.</p></div>
    <div><p class="fh">Product</p><a href="/#top">Search</a><a href="/feed/">After an action</a><a href="/lists/">Lists</a><a href="/watching/">Watching</a><a href="/method/">Method</a></div>
    <div><p class="fh">Sources</p><a href="https://www.sec.gov/data-research/sec-markets-data/form-d-data-sets">Form D data sets</a>
      <a href="https://www.sec.gov/enforcement-litigation/litigation-releases">Litigation releases</a>
      <a href="https://www.sec.gov/enforcement-litigation/administrative-proceedings">Administrative proceedings</a></div>
    <div><p class="fh">About</p><a href="/method/#corrections">Corrections</a><a href="/method/">How matching works</a><a href="mailto:{CONTACT}">{CONTACT}</a></div>
  </div>
  <div class="wordmark" aria-hidden="true">{SITE_NAME}</div>
</footer>"""


def social_meta(title: str, desc: str, path: str) -> str:
    """Canonical address and link-preview tags. Every page shares one preview image."""
    url = SITE_URL + path
    return (f'<link rel="canonical" href="{escape(url)}">\n'
            f'<meta property="og:type" content="website"><meta property="og:site_name" content="{SITE_NAME}">\n'
            f'<meta property="og:title" content="{escape(title)}"><meta property="og:description" content="{escape(desc)}">\n'
            f'<meta property="og:url" content="{escape(url)}"><meta property="og:image" content="{SITE_URL}/img/og.png?v=2">\n'
            f'<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">\n'
            f'<meta name="twitter:card" content="summary_large_image"><meta name="twitter:image" content="{SITE_URL}/img/og.png?v=2">\n'
            f'<meta property="og:image:alt" content="Seriescheck: check the raise before you wire.">\n'
            f'<link rel="alternate" type="application/rss+xml" title="{SITE_NAME}: raised after an enforcement action" href="/feed.xml">')


def page(title: str, body: str, *, description: str = "", path: str = "") -> str:
    desc = description or "Fundraising history from SEC Form D filings, linked to public SEC enforcement records."
    return bust(f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title>
<meta name="description" content="{escape(desc)}">
{social_meta(title, desc, path) if path else ""}
<meta name="theme-color" media="(prefers-color-scheme: light)" content="#ffffff"><meta name="theme-color" media="(prefers-color-scheme: dark)" content="#000000">
<script>(function(){{try{{var t=localStorage.getItem("theme");if(!t)t=matchMedia("(prefers-color-scheme: light)").matches?"light":"dark";if(t==="light")document.documentElement.dataset.theme="light"}}catch(e){{}}}})()</script>
<link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" href="/img/mark.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="/apple-touch-icon.png"><link rel="manifest" href="/site.webmanifest">
<link rel="stylesheet" href="/style.css">
</head><body>
<a class="skip" href="#main">Skip to content</a>
{NAV}
<main id="main" tabindex="-1">{body}</main>
{FOOTER}
<script src="/app.js" defer></script>
<script src="/watch.js" defer></script>
</body></html>""")


# ------------------------------------------------------------------ data

def load(con):
    offering = {}
    have = {r[1] for r in con.execute("PRAGMA table_info(offering)")}
    cols = [c for c in ("accessionnumber", "totalofferingamount", "totalamountsold", "federalexemptions_items_list",
                        "industrygrouptype", "salescomm_dollaramount", "findersfee_dollaramount") if c in have]
    for o in con.execute(f"SELECT {', '.join(cols)} FROM offering"):
        offering[o[0]] = dict(o)
    if con.execute("SELECT 1 FROM sqlite_master WHERE name='cf_disclosure'").fetchone():
        # Form C states a target and a maximum; the maximum is shown as the offering size.
        for acc, target, maximum, comp in con.execute(
                "SELECT accession_number, offeringamount, maximumofferingamount, compensationamount FROM cf_disclosure"):
            offering[acc] = {"accessionnumber": acc, "totalofferingamount": maximum or target,
                             "totalamountsold": "", "federalexemptions_items_list": "REGCF",
                             "cf_compensation": comp or ""}
    decisions = {k: v for k, v in load_decisions(con).items() if v.get("decision") == "confirmed"}
    labels = load_labels()
    actions = {a["action_id"]: {**dict(a), "label": labels.get(a["action_id"])} for a in con.execute("SELECT * FROM actions")}
    confirmed: dict[str, list[dict]] = defaultdict(list)
    for (pid, aid), d in decisions.items():
        if aid in actions:
            confirmed[pid].append({**actions[aid], "decision": d})
    for lst in confirmed.values():
        lst.sort(key=lambda a: a["date"])
    return offering, confirmed, len(actions)


def person_rows(con):
    records: dict[str, list[dict]] = defaultdict(list)
    for r in con.execute("SELECT * FROM person_records ORDER BY filing_date"):
        records[r["person_id"]].append(dict(r))
    persons = {p["person_id"]: dict(p) for p in con.execute("SELECT * FROM persons")}
    return persons, records


def _none(v) -> str:
    v = (v or "").strip()
    return "" if v.lower() in ("", "none", "n/a", "na", "0", "-") else v


def _crd(v) -> str:
    """CRD numbers appear both with and without leading zeros (20277, 000020277)."""
    v = _none(v)
    return (v.lstrip("0") or v) if v else v


def load_recipients(con) -> dict[str, list[dict]]:
    """Sales compensation recipients (brokers and finders) by accession number."""
    out: dict[str, list[dict]] = defaultdict(list)
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name='recipients'").fetchone():
        return out
    for r in con.execute("""SELECT accessionnumber, recipientname, recipientcrdnumber, associatedbdname,
                                   associatedbdcrdnumber, city, stateorcountry FROM recipients"""):
        name = _none(r["recipientname"])
        if not name:
            continue
        out[r["accessionnumber"]].append({
            "name": name, "crd": _crd(r["recipientcrdnumber"]), "bd": _none(r["associatedbdname"]),
            "bd_crd": _crd(r["associatedbdcrdnumber"]),
            "place": ", ".join(x for x in (_none(r["city"]), _none(r["stateorcountry"])) if x)})
    return out


def brokercheck(crd: str, firm: bool) -> str:
    return f"https://brokercheck.finra.org/{'firm' if firm else 'individual'}/summary/{escape(crd)}"


def load_recipient_actions(con) -> dict[str, list[dict]]:
    """SEC actions confirmed in review for a broker or finder, by recipient key."""
    actions = {a["action_id"]: dict(a) for a in con.execute("SELECT * FROM actions")}
    out: dict[str, list[dict]] = defaultdict(list)
    for (key, aid), d in load_recipient_decisions().items():
        if d.get("decision") == "confirmed" and aid in actions:
            out[key].append({**actions[aid], "decision": d})
    for v in out.values():
        v.sort(key=lambda a: a["date"])
    return out


def recipients_block(recs: list[dict], recipients: dict, offering: dict, rec_actions: dict | None = None) -> str:
    rec_actions = rec_actions or {}
    agg: dict[str, dict] = {}
    for r in recs:
        for x in recipients.get(r["accessionnumber"], []):
            key = (x["crd"] or x["name"].upper())
            e = agg.setdefault(key, {**x, "n": 0, "issuers": set()})
            e["n"] += 1
            e["issuers"].add(r["issuer"] or "")
    comm = sum(_num(offering.get(r["accessionnumber"], {}).get("salescomm_dollaramount")) for r in recs)
    fees = sum(_num(offering.get(r["accessionnumber"], {}).get("findersfee_dollaramount")) for r in recs)
    totals = (f'<div class="facts" style="margin:0 0 18px"><div class="fact"><b>{money(str(comm)) if comm else "$0"}</b><span>Sales commissions reported</span></div>'
              f'<div class="fact"><b>{money(str(fees)) if fees else "$0"}</b><span>Finder fees reported</span></div>'
              f'<div class="fact"><b>{len(agg)}</b><span>Brokers and finders named</span></div></div>')
    if not agg:
        return totals + '<p class="muted">None of these filings name a broker or finder who was paid to sell the offering.</p>'
    rows = []
    for e in sorted(agg.values(), key=lambda e: (-e["n"], e["name"]))[:40]:
        firm = (e["crd"] and e["crd"] == e["bd_crd"]) or looks_like_entity(e["name"])
        who = escape(e["name"])
        if e["crd"]:
            who = f'<a href="{brokercheck(e["crd"], firm)}" rel="noopener">{who}</a> <span class="muted small mono">CRD {escape(e["crd"])}</span>'
        else:
            who += ' <span class="tag gray">no CRD listed</span>'
        bd = ""
        if e["bd"] and e["bd"].upper() != e["name"].upper():
            bd = escape(e["bd"])
            if e["bd_crd"]:
                bd = f'<a href="{brokercheck(e["bd_crd"], True)}" rel="noopener">{bd}</a>'
        acts = rec_actions.get(recipient_key(e["name"], e["crd"]), [])
        if acts:
            who += "".join(
                f'<div class="small" style="margin-top:6px"><span class="flag">Reviewed enforcement action</span> '
                f'<a href="{escape(a["url"])}" rel="noopener"><span translate="no">{escape(a["release_no"])}</span></a> · {escape(a["date"])}'
                f'<div class="muted">{escape(a["decision"].get("reason", ""))}</div></div>' for a in acts)
        rows.append(f"<tr><td>{who}</td><td>{bd}</td><td>{escape(e['place'])}</td><td class='num'>{e['n']}</td></tr>")
    return (totals + '<div class="scroll-x"><table class="table"><thead><tr><th>Paid to</th><th>Broker-dealer</th><th>Location</th>'
            f'<th>Filings</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
            '<p class="muted small" style="margin-top:14px;max-width:52em">From the "sales compensation" part of Form D. A CRD number '
            'is FINRA\'s registration ID; follow the link to check it on BrokerCheck. "No CRD listed" means the filer gave none, '
            'which can happen for foreign firms or people not registered as brokers. A broker or finder is flagged with an '
            'enforcement action only after two reviews; large broker-dealers named in many SEC actions are not matched here, '
            'so check their BrokerCheck record.</p>')


def coraisers_block(pid: str, recs: list[dict], by_acc: dict, persons: dict, confirmed: dict, with_pages: set) -> str:
    shared: Counter = Counter()
    for r in recs:
        for other in by_acc.get(r["accessionnumber"], ()):
            if other != pid:
                shared[other] += 1
    if not shared:
        return '<p class="muted">No one else is named on these filings.</p>'
    flagged = [o for o in shared if o in confirmed]
    top = sorted(shared, key=lambda o: (o not in confirmed, -shared[o], persons[o]["name"]))[:24]
    cards = []
    for o in top:
        q = persons[o]
        name = escape(q["name"])
        href = f"/p/{escape(q['slug'])}/" if o in with_pages else f"/person/?id={o}"
        tag = '<span class="flag">Reviewed enforcement action</span>' if o in confirmed else ""
        cards.append(f'<a class="co{" hot" if o in confirmed else ""}" href="{href}"><b>{name}</b>{tag}'
                     f'<span>{shared[o]} shared filing{"s" if shared[o] != 1 else ""} · {q["n_issuers"]} issuers overall</span></a>')
    note = ""
    if flagged:
        note = (f'<div class="notice" style="margin:0 0 18px"><p>{len(flagged)} of the {len(shared)} people named alongside this person '
                f'{"has" if len(flagged) == 1 else "have"} a reviewed enforcement action of their own. Being named on the same filing '
                f'means they held a role in the same offering, nothing more.</p></div>')
    more = f'<p class="muted small" style="margin-top:12px">Showing {len(top)} of {len(shared)}.</p>' if len(shared) > len(top) else ""
    return note + f'<div class="cos">{"".join(cards)}</div>' + more


# ------------------------------------------------------------------ graphics

def timeline_svg(recs: list[dict], acts: list[dict]) -> str:
    """Filings as white ticks on a year axis, SEC actions as blue squares."""
    dates = [r["filing_date"] for r in recs if r["filing_date"]] + [a["date"] for a in acts]
    if not dates:
        return ""
    y0 = int(min(dates)[:4]); y1 = max(int(max(dates)[:4]), y0) + 1
    W, H, L, R = 1000, 150, 20, 20

    def x(d: str) -> float:
        t = datetime.fromisoformat(d[:10])
        f = (t.year - y0) + (t.timetuple().tm_yday / 366)
        return L + (W - L - R) * f / (y1 - y0)

    parts = [f'<line x1="{L}" y1="96" x2="{W - R}" y2="96" stroke="#262b30"/>']
    step = max(1, math.ceil((y1 - y0) / 12))
    for y in range(y0, y1 + 1, step):
        xx = L + (W - L - R) * (y - y0) / (y1 - y0)
        parts.append(f'<line x1="{xx:.1f}" y1="92" x2="{xx:.1f}" y2="100" stroke="#6a7681"/>'
                     f'<text x="{xx:.1f}" y="124" fill="#6a7681" font-family="Geist Mono,monospace" font-size="12" text-anchor="middle">{y}</text>')
    stack: Counter = Counter()
    for r in recs:
        xx = x(r["filing_date"]); b = round(xx / 6)
        stack[b] += 1
        h = 22 + 5 * min(stack[b] - 1, 8)
        parts.append(f'<rect x="{xx - 1:.1f}" y="{96 - h}" width="2" height="{h}" fill="#fff" class="tk" opacity=".85">'
                     f'<title>{escape(r["filing_date"])}: {escape(r["issuer"] or "")}</title></rect>')
    for a in acts:
        xx = x(a["date"])
        parts.append(f'<line x1="{xx:.1f}" y1="30" x2="{xx:.1f}" y2="96" stroke="#1e6ef3" stroke-dasharray="3 3"/>'
                     f'<rect x="{xx - 6:.1f}" y="18" width="12" height="12" fill="#1e6ef3"><title>{escape(a["date"])}: SEC {escape(a["release_no"])}</title></rect>')
    legend = ('<g font-family="Geist Mono,monospace" font-size="12" fill="#9aa3ab">'
              f'<rect x="{L}" y="140" width="2" height="10" fill="#fff"/><text x="{L + 10}" y="149">Form D filing</text>'
              f'<rect x="{L + 130}" y="139" width="10" height="10" fill="#1e6ef3"/><text x="{L + 148}" y="149">Reviewed enforcement action</text></g>')
    return (f'<div class="scroll-x tl"><svg class="timeline" viewBox="0 0 {W} {H + 10}" role="img" aria-label="Timeline of filings and SEC actions">'
            + "".join(parts) + legend + "</svg></div>")


def graph_svg(name: str, recs: list[dict], linked_issuers: set[str], issuer_pages: set[str] = frozenset()) -> str:
    """The person in the middle, the issuers they were named on around them."""
    issuers: dict[str, dict] = {}
    for r in recs:
        if r["cik"]:
            e = issuers.setdefault(r["cik"], {"name": r["issuer"] or "", "n": 0})
            e["n"] += 1
    items = sorted(issuers.items(), key=lambda kv: -kv[1]["n"])[:18]
    if not items:
        return ""
    W, H, cx, cy = 1400, 560, 700, 280
    parts = []
    n = len(items)
    for i, (cik, e) in enumerate(items):
        a = -math.pi / 2 + 2 * math.pi * i / n
        rx, ry = 380, 210
        x, y = cx + rx * math.cos(a), cy + ry * math.sin(a)
        hot = cik in linked_issuers
        label = e["name"] if len(e["name"]) <= 30 else e["name"][:28] + "…"
        anchor = "start" if math.cos(a) > 0.2 else "end" if math.cos(a) < -0.2 else "middle"
        dx = 14 if anchor == "start" else -14 if anchor == "end" else 0
        dy = 4 if anchor != "middle" else (-14 if math.sin(a) < 0 else 22)
        parts.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.1f}" y2="{y:.1f}" stroke="{"#1e6ef3" if hot else "#2a2f34"}" stroke-width="{2 if hot else 1}"/>')
        node = (f'<rect x="{x - 7:.1f}" y="{y - 7:.1f}" width="14" height="14" fill="{"#1e6ef3" if hot else "#fff"}"{"" if hot else ' class="nd"'}/>'
                f'<text x="{x + dx:.1f}" y="{y + dy:.1f}" fill="#c9ced3" font-size="13" font-family="Geist,sans-serif" text-anchor="{anchor}">{escape(label)}</text>')
        href = f"/i/{int(cik)}/" if cik in issuer_pages else f"/company/?cik={int(cik)}"
        parts.append(f'<a href="{href}">{node}</a>')
    parts.append(f'<rect x="{cx - 22}" y="{cy - 22}" width="44" height="44" fill="#1e6ef3"/>'
                 f'<text x="{cx}" y="{cy + 48}" fill="#fff" font-size="15" font-family="Geist,sans-serif" text-anchor="middle">{escape(name)}</text>')
    more = f'<text x="{W - 10}" y="{H - 8}" fill="#6a7681" font-size="12" font-family="Geist Mono,monospace" text-anchor="end">showing {n} of {len(issuers)} issuers</text>' if len(issuers) > n else ""
    return f'<div class="scroll-x"><svg class="graph" viewBox="0 0 {W} {H}" role="group" aria-label="Issuers this person was named on">{"".join(parts)}{more}</svg></div>'


# ------------------------------------------------------------------ pages

FILING_ROWS = 250   # longer tables load the rest from /d/ on request


def filings_table(recs: list[dict], offering: dict, after: str | None, issuer_pages: set[str], pid: str = "") -> str:
    rows = []
    ordered = sorted(recs, key=lambda x: x["filing_date"], reverse=True)
    for r in ordered[:FILING_ROWS]:
        o = offering.get(r["accessionnumber"], {})
        flag = '<span class="tag">after an enforcement action</span>' if after and r["filing_date"] > after else ""
        if r.get("form") == "C":
            flag = '<span class="tag gray">Form C crowdfunding</span>' + flag
        issuer = escape(r["issuer"] or "Unknown issuer")
        if r["cik"] and r["cik"] in issuer_pages:
            issuer = f'<a href="/i/{int(r["cik"])}/">{issuer}</a>'
        elif (r["cik"] or "").isdigit():
            issuer = f'<a href="/company/?cik={int(r["cik"])}">{issuer}</a>'
        link = edgar_filing_url(r["cik"], r["accessionnumber"]) if r["cik"] else ""
        source = f'<a href="{link}" rel="noopener">EDGAR</a>' if link else ""
        rows.append(
            f"<tr><td class='num'>{escape(r['filing_date'])}</td><td>{issuer}{flag}</td>"
            f"<td>{escape(r['roles'] or '')}</td>"
            f"<td class='num'>{money(o.get('totalofferingamount'))}</td><td class='num'>{money(o.get('totalamountsold'))}</td>"
            f"<td>{escape(exemptions(o.get('federalexemptions_items_list')))}</td>"
            f"<td>{source}</td></tr>")
    more = ""
    if len(ordered) > FILING_ROWS:
        more = (f'<p class="muted small" style="margin-top:14px" data-more-wrap>Showing the latest {FILING_ROWS} of {len(ordered):,} filings. '
                f'<button class="btn btn-line" type="button" data-more-filings="{escape(pid)}" data-after="{escape(after or "")}">Show all {len(ordered):,}</button></p>'
                '<script src="/person.js" defer></script>')
    return ("<div class='scroll-x'><table class='table'" + (f" data-pid='{escape(pid)}' data-capped='1'" if more else "")
            + "><thead><tr><th>Filed</th><th>Issuer</th><th>Role</th><th>Offering</th>"
            "<th>Sold</th><th>Exemption</th><th>Source</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>" + more)


def actions_block(acts: list[dict]) -> str:
    if not acts:
        return ('<div class="notice"><p>No reviewed enforcement action is linked to this person. That is not a clean bill '
                'of health: most state regulators, FINRA and the criminal courts are not checked yet, and links are only published '
                'after two reviews.</p></div>')
    items = []
    for a in acts:
        d = a["decision"]
        items.append(
            f'<div class="action"><div class="when">{escape(a["date"])} · {kind_label(a["kind"])} <span translate="no">{escape(a["release_no"])}</span></div>'
            f'<h3>{escape(a["respondents"])}</h3>{label_html(a)}'
            f'<a class="src" href="{escape(a["url"])}" rel="noopener">{"Read the SEC record" if a["kind"] in ("litigation", "admin") else "Read the state order"} →</a>'
            f'<div class="why"><b>Why this is linked:</b> {escape(d.get("reason", ""))}'
            + (f' <a href="{escape(d["source"])}" rel="noopener">Source document →</a>'
               if str(d.get("source", "")).startswith("https://") else "") + '</div></div>')
    return "".join(items)


def _case_key(a: dict) -> tuple:
    """Releases about the same case share their caption (respondents) and family."""
    fam = "sec" if a["kind"] in ("litigation", "admin") else a["kind"]
    return fam, re.sub(r"[^a-z0-9]+", " ", (a.get("respondents") or "").lower()).strip()


def anchor_action(acts: list[dict]) -> dict | None:
    """The first reviewed action that counts for "raised after an action".
    Procedural orders (fund administration, distributions: label type "other") do
    not count, and neither does any release in a case that ended in the
    defendant's favour (dismissed, or a win at trial)."""
    lost = {_case_key(a) for a in acts
            if (a.get("label") or {}).get("type") == "dismissal_or_win"
            or (a.get("label") or {}).get("outcome") == "dismissed"}
    for a in acts:
        lab = a.get("label") or {}
        if lab.get("type") == "other" or _case_key(a) in lost:
            continue
        return a
    return None


def person_page(p: dict, recs: list[dict], acts: list[dict], offering: dict, issuer_pages: set[str],
                co_html: str = "", rec_html: str = "") -> str:
    anchor = anchor_action(acts)
    first_action = anchor["date"] if anchor else None
    places = json.loads(p["places"])
    n_after = sum(1 for r in recs if first_action and r["filing_date"] > first_action)
    party_cores = {core_name(n) for a in acts for n, is_ent, _ in split_parties(a["respondents"] or "") if is_ent}
    linked = {r["cik"] for r in recs if r["cik"] and r["issuer"]
              and issuer_overlap(party_cores, {core_name(r["issuer"])})}
    n_c = sum(1 for r in recs if r.get("form") == "C")
    n_d = p["n_filings"] - n_c
    kinds = (f"{n_d} Form D and {n_c} Form C crowdfunding filing{'s' if n_c != 1 else ''}" if n_c and n_d
             else f"{n_c} Form C crowdfunding filing{'s' if n_c != 1 else ''}" if n_c
             else f"{n_d} Form D filing{'s' if n_d != 1 else ''}")
    summary = (f"Named on {kinds} "
               f"for {p['n_issuers']} issuer{'s' if p['n_issuers'] != 1 else ''}, "
               f"{p['first_date'][:4]} to {p['last_date'][:4]}.")
    after = ""
    if n_after:
        after = (f'<div class="notice"><p>{n_after} of these filings came after the first reviewed enforcement action below. '
                 f'This is a timeline from public records, not a finding. Whether any rule applied depends on the type '
                 f'of action and its date; see the <a href="/method/">method</a>.</p></div>')
    body = f"""<section class="page-head"><div class="wrap">
<div class="crumbs"><a href="/">Seriescheck</a> / People</div>
<span class="label">Person</span>
<h1 class="h-l" style="margin-top:18px">{escape(p['name'])}</h1>
<p class="lede">{escape(summary)}{' Addresses given: ' + escape('; '.join(places[:4])) + '.' if places else ''}</p>
<div class="facts">
  <div class="fact"><b>{p['n_filings']}</b><span>Offering filings</span></div>
  <div class="fact"><b>{p['n_issuers']}</b><span>Issuers</span></div>
  <div class="fact"><b>{p['first_date'][:4] if p['first_date'][:4] == p['last_date'][:4] else p['first_date'][:4] + '–' + p['last_date'][2:4]}</b><span>Years named</span></div>
  <div class="fact{' hl' if acts else ''}"><b>{len(acts)}</b><span>Reviewed enforcement actions</span></div>
</div>
{after}
<div class="tools no-print"><button class="btn btn-blue" type="button" data-watch="p:{p['person_id']}" data-name="{escape(p['name'])}" data-url="/p/{escape(p['slug'])}/">Watch this person</button>
{f'<a class="btn btn-line" href="/rss/p/{escape(p["slug"])}.xml">RSS for this person</a>' if acts else ''}
<button class="btn btn-line" type="button" data-print>Print this check</button>
<button class="btn btn-line" type="button" data-csv="filings" data-name="{escape(p['slug'])}-form-d-filings.csv">Download filings (CSV)</button>
<a class="btn btn-line" href="mailto:{CONTACT}?subject={quote('Seriescheck correction: ' + p['name'])}&amp;body={quote(SITE_URL + '/p/' + p['slug'] + '/')}">Report a problem</a></div>
<p class="print-only small">Checked {date.today().isoformat()} at {SITE_URL.split('//')[1]}/p/{escape(p['slug'])}/ · Sources: SEC Form D data sets and SEC enforcement records. A link to an enforcement action means public records appear to name the same person, not that they did anything wrong in any raise shown.</p>
</div></section>
<section class="block"><div class="wrap"><h2>Timeline</h2>{timeline_svg(recs, acts)}</div></section>
<section class="block"><div class="wrap"><h2>Enforcement actions</h2>{actions_block(acts)}</div></section>
<section class="block"><div class="wrap"><h2>Issuers</h2>{graph_svg(p['name'], recs, linked, issuer_pages)}</div></section>
{f'<section class="block"><div class="wrap"><h2>Named alongside</h2>{co_html}</div></section>' if co_html else ''}
{f'<section class="block"><div class="wrap"><h2>Paid to sell these raises</h2>{rec_html}</div></section>' if rec_html else ''}
<section class="block" data-table="filings"><div class="wrap"><h2>{'Filings' if n_c else 'Form D filings'} that name this person</h2>
{filings_table(recs, offering, first_action, issuer_pages, p["person_id"])}
<p class="muted small" style="margin-top:22px;max-width:52em">Form D is filed by the company, not by the person, and the SEC
does not approve it. Names and addresses are as the filer typed them. Records were grouped into this person because the names
agree and they share an issuer, a street address, or a city and middle initial. <a href="/method/">More on matching</a>.</p>
</div></section>"""
    return page(f"{p['name']} | {SITE_NAME}", body, description=f"{p['name']}: {summary}", path=f"/p/{p['slug']}/")


def issuer_page(cik: str, name: str, people: list[tuple[dict, bool]]) -> str:
    rows = "".join(
        f"<tr><td><a href='/p/{escape(p['slug'])}/'>{escape(p['name'])}</a>"
        f"{' <span class=tag>reviewed enforcement action</span>' if flagged else ''}</td>"
        f"<td class='num'>{p['n_issuers']}</td><td class='num'>{p['first_date'][:4]}–{p['last_date'][:4]}</td></tr>"
        for p, flagged in sorted(people, key=lambda x: (not x[1], x[0]["name"])))
    body = f"""<section class="page-head"><div class="wrap">
<div class="crumbs"><a href="/">Seriescheck</a> / Issuers</div>
<span class="label">Issuer</span>
<h1 class="h-m" style="margin-top:18px;max-width:20em">{escape(name)}</h1>
<p class="lede">CIK <span translate="no">{int(cik)}</span> · <a href="{edgar_company_url(cik)}" rel="noopener">All its Form D filings on EDGAR →</a></p>
<div class="tools no-print"><a class="btn btn-blue" href="/company/?cik={int(cik)}">Full company check <span>→</span></a>
<button class="btn btn-line" type="button" data-watch="c:{int(cik)}" data-name="{escape(name)}" data-url="/company/?cik={int(cik)}">Watch this company</button></div>
</div></section>
<section class="block"><div class="wrap"><h2>People named on its filings</h2>
<div class="scroll-x"><table class="table"><thead><tr><th>Person</th><th>Issuers</th><th>Years</th></tr></thead><tbody>{rows}</tbody></table></div>
<p class="muted small" style="margin-top:18px">Only people with their own page are listed here. The <a href="/company/?cik={int(cik)}">full company check</a> lists everyone named, every filing and who was paid to sell.</p>
</div></section>"""
    return page(f"{name} | {SITE_NAME}", body, path=f"/i/{int(cik)}/",
                description=f"People named on SEC Form D filings for {name}, CIK {int(cik)}.")


def feed_rows(entries: list[dict], limit: int) -> str:
    return "".join(
        f"<tr><td class='num'>{escape(e['filed'])}</td><td><a href='/p/{escape(e['slug'])}/'>{escape(e['name'])}</a></td>"
        f"<td>{escape(e['issuer'])}</td><td class='num'><a href='{escape(e['action_url'])}' rel='noopener'>{escape(e['action_no'])}</a> · {escape(e['action_date'])}</td>"
        f"<td class='num'>{e['gap']}</td></tr>"
        for e in entries[:limit]) or "<tr><td colspan=5>No reviewed matches yet.</td></tr>"


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def after_people(persons: dict, records: dict, confirmed: dict, offering: dict) -> list[dict]:
    """One entry per person with a reviewed enforcement action: the action, and every
    Form D filing dated after the first reviewed action."""
    out = []
    for pid, acts in confirmed.items():
        p = persons.get(pid)
        if not p:
            continue
        first = anchor_action(acts)
        raises = []
        for r in sorted(records[pid], key=lambda x: x["filing_date"]):
            if first and r["filing_date"] > first["date"]:
                o = offering.get(r["accessionnumber"], {})
                raises.append({"filed": r["filing_date"], "issuer": r["issuer"] or "", "cik": r["cik"],
                               "acc": r["accessionnumber"], "sold": _num(o.get("totalamountsold")),
                               "offered": o.get("totalofferingamount"), "city": r.get("city") or "",
                               "state": r.get("state") or ""})
        gap = ((datetime.fromisoformat(raises[0]["filed"]) - datetime.fromisoformat(first["date"])).days / 365.25
               if raises else None)
        out.append({"pid": pid, "name": p["name"], "slug": p["slug"], "places": json.loads(p["places"]),
                    "acts": acts, "raises": raises, "gap": gap,
                    "sold": sum(x["sold"] for x in raises), "latest": raises[-1]["filed"] if raises else ""})
    out.sort(key=lambda e: e["latest"], reverse=True)
    return out


def mini_timeline(e: dict) -> str:
    """Action square, then one tick per later filing, on a shared year axis."""
    dates = [a["date"] for a in e["acts"]] + [r["filed"] for r in e["raises"]]
    y0, y1 = int(min(dates)[:4]), int(max(dates)[:4]) + 1
    W, L, R = 600, 8, 8

    def x(d):
        t = datetime.fromisoformat(d[:10])
        return L + (W - L - R) * ((t.year - y0) + t.timetuple().tm_yday / 366) / (y1 - y0)
    parts = [f'<line x1="{L}" y1="40" x2="{W - R}" y2="40" class="ax"/>']
    for r in e["raises"]:
        parts.append(f'<rect x="{x(r["filed"]) - 1:.1f}" y="20" width="2" height="20" class="tk"/>')
    for a in e["acts"]:
        parts.append(f'<rect x="{x(a["date"]) - 5:.1f}" y="10" width="10" height="10" fill="#1e6ef3"/>'
                     f'<line x1="{x(a["date"]):.1f}" y1="20" x2="{x(a["date"]):.1f}" y2="40" stroke="#1e6ef3" stroke-dasharray="2 2"/>')
    parts.append(f'<text x="{L}" y="56" class="yr">{y0}</text><text x="{W - R}" y="56" class="yr" text-anchor="end">{y1 - 1}</text>')
    return f'<svg class="mini" viewBox="0 0 {W} 60" preserveAspectRatio="none" aria-hidden="true">{"".join(parts)}</svg>'


def after_card(e: dict) -> str:
    kinds = sorted({a["kind"] for a in e["acts"]})
    r506 = any((a.get("label") or {}).get("rule_506d_type") for a in e["acts"])
    years = sorted({r["filed"][:4] for r in e["raises"]})
    issuers = " ".join(r["issuer"] for r in e["raises"])
    q = " ".join([e["name"], issuers, " ".join(e["places"])]).lower()
    acts = "".join(
        f'<a class="act" href="{escape(a["url"])}" rel="noopener"><b>{escape(a["date"])}</b> {kind_label(a["kind"])} '
        f'{escape(a["release_no"])}{" · " + escape(TYPE_LABELS.get(a["label"]["type"], "")) if a.get("label") else ""}'
        f'{" <em>506(d)-type</em>" if (a.get("label") or {}).get("rule_506d_type") else ""} <span>→</span></a>' for a in e["acts"])
    rows = "".join(
        f'<tr><td class="num">{escape(r["filed"])}</td><td>{escape(r["issuer"])}</td>'
        f'<td class="num">{money(str(r["sold"])) if r["sold"] else "$0"}</td>'
        f'<td class="num"><a href="https://www.sec.gov/Archives/edgar/data/{int(r["cik"]) if r["cik"] else 0}/{escape(r["acc"].replace("-", ""))}/" rel="noopener">filing</a></td></tr>'
        for r in reversed(e["raises"][-6:]))
    more = (f'<p class="muted small" style="margin:10px 0 0">and {len(e["raises"]) - 6} earlier, on the '
            f'<a href="/p/{escape(e["slug"])}/">person page</a>.</p>') if len(e["raises"]) > 6 else ""
    gap = f'{e["gap"]:.1f}' if e["gap"] is not None else ""
    return f"""<article class="pcard" data-q="{escape(q)}" data-kind="{' '.join(kinds)}" data-years="{' '.join(years)}"
 data-sold="{e['sold']:.0f}" data-gap="{gap or 0}" data-latest="{escape(e['latest'])}" data-r506="{1 if r506 else 0}">
<header><div><h3><a href="/p/{escape(e['slug'])}/">{escape(e['name'])}</a></h3>
<p class="muted small">{escape('; '.join(e['places'][:3]))}</p></div>
<dl><div><dt>Raises after</dt><dd>{len(e['raises'])}</dd></div><div><dt>Sold after</dt><dd>{money(str(e['sold'])) if e['sold'] else '$0'}</dd></div>
<div><dt>First raise after</dt><dd>{gap + ' yrs' if gap else '–'}</dd></div></dl></header>
{mini_timeline(e)}
<div class="acts">{acts}</div>
<div class="scroll-x"><table class="table compact"><thead><tr><th>Filed</th><th>Issuer</th><th>Sold</th><th>Source</th></tr></thead><tbody>{rows}</tbody></table></div>{more}
</article>"""


def year_bars(people: list[dict]) -> str:
    by: Counter = Counter()
    n: Counter = Counter()
    for e in people:
        for r in e["raises"]:
            by[r["filed"][:4]] += r["sold"]
            n[r["filed"][:4]] += 1
    if not by:
        return '<p class="muted">No data yet.</p>'
    ys = list(range(int(min(by)), int(max(by)) + 1))
    top = max(by.values()) or 1
    cols = "".join(
        f'<div class="col"><i style="height:{max(2, 100 * by[str(y)] / top):.1f}%" data-t="{y}: {money(str(by[str(y)]))} sold, {n[str(y)]} filings"></i><span>{str(y)[2:] if len(ys) > 8 else y}</span></div>'
        for y in ys)
    rows = "".join(f'<tr><td>{y}</td><td class="num">{money(str(by[str(y)]))}</td><td class="num">{n[str(y)]}</td></tr>' for y in ys)
    return (f'<div class="vbars" aria-hidden="true">{cols}</div>'
            f'<details class="more"><summary>Numbers behind this chart</summary><div><table class="table"><thead><tr>'
            f'<th scope="col">Year</th><th scope="col">Sold</th><th scope="col">Filings</th></tr></thead><tbody>{rows}</tbody></table></div></details>')


def gap_hist(people: list[dict]) -> str:
    buckets = [("Under 1 year", 0, 1), ("1 to 2 years", 1, 2), ("2 to 5 years", 2, 5), ("5 to 10 years", 5, 10), ("10+ years", 10, 999)]
    gaps = [e["gap"] for e in people if e["gap"] is not None]
    counts = [sum(1 for g in gaps if lo <= g < hi) for _, lo, hi in buckets]
    top = max(counts + [1])
    return '<div class="hbars">' + "".join(
        f'<div class="row"><span>{label}</span><div class="track"><i style="width:{100 * c / top:.1f}%"></i></div><b>{c}</b></div>'
        for (label, _, _), c in zip(buckets, counts)) + "</div>"


def feed_page(everyone: list[dict]) -> str:
    people = [e for e in everyone if e["raises"]]
    n_raises = sum(len(e["raises"]) for e in people)
    n_issuers = len({r["cik"] for e in people for r in e["raises"] if r["cik"]})
    gaps = sorted(e["gap"] for e in people if e["gap"] is not None)
    median = f"{gaps[len(gaps) // 2]:.1f}" if gaps else "–"
    years = sorted({r["filed"][:4] for e in people for r in e["raises"]}, reverse=True)
    year_opts = "".join(f'<option value="{y}">{y}</option>' for y in years)
    cards = "".join(after_card(e) for e in people) or '<div class="empty">No reviewed matches yet.</div>'
    chk = ('<label class="chk"><input type="checkbox" name="r506"> 506(d)-type events only</label>'
           if any(a.get("label") for e in people for a in e["acts"]) else "")
    body = f"""<section class="page-head"><div class="wrap">
<div class="crumbs"><a href="/">Seriescheck</a> / After an action</div>
<span class="label">Raised after an enforcement action</span>
<h1 class="h-l" style="margin-top:18px">Raised again.</h1>
<p class="lede">People named in a reviewed enforcement action who were later named on new Form D filings. A raise after an
action is not by itself improper; whether Rule 506(d) applied depends on the action, its date and the person's role.</p>
<div class="facts">
  <div class="fact hl"><b>{len(people)}</b><span>Raised again, of {len(everyone)} with a reviewed action</span></div>
  <div class="fact"><b>{n_raises:,}</b><span>Filings after the action</span></div>
  <div class="fact"><b>{n_issuers:,}</b><span>Issuers they raised for after</span></div>
  <div class="fact"><b>{median}</b><span>Median years to the next raise</span></div>
</div>
<div class="tools"><a class="btn btn-line" href="/data/raised-after-an-action.csv" download>Download this list (CSV)</a>
<a class="btn btn-line" href="/data/reviewed-links.csv" download>All reviewed links (CSV)</a>
<a class="btn btn-line" href="/feed.xml">RSS feed</a></div>
</div></section>
<section class="block"><div class="wrap">
<div class="chart-grid">
  <div class="panel" data-reveal><h2>Money raised after an action, by year</h2><p class="sub">Total sold, as reported on Form D</p>{year_bars(people)}</div>
  <div class="panel" data-reveal><h2>Time from action to next raise</h2><p class="sub">One count per person</p>{gap_hist(people)}</div>
</div>
</div></section>
<section class="block"><div class="wrap">
<form class="filters" data-filters onsubmit="return false">
  <label class="fsearch"><span class="sr">Search</span><input type="search" name="q" placeholder="Search a person, issuer or city" data-short="Person, issuer or city" autocomplete="off"></label>
  <div class="seg" role="group" aria-label="Action type">
    <button type="button" data-kind="" class="on">All</button><button type="button" data-kind="litigation">Court cases</button><button type="button" data-kind="admin">SEC orders</button><button type="button" data-kind="tx">Texas orders</button><button type="button" data-kind="ca">California orders</button>
  </div>
  <select name="year" aria-label="Year filed"><option value="">Any year</option>{year_opts}</select>
  <select name="min" aria-label="Amount sold"><option value="0">Any amount</option><option value="1000000">$1M+ sold</option><option value="10000000">$10M+ sold</option><option value="100000000">$100M+ sold</option></select>
  {chk}
  <select name="sort" aria-label="Sort"><option value="latest">Newest raise</option><option value="sold">Most sold</option><option value="gap">Soonest after action</option><option value="name">Name</option></select>
</form>
<p class="count muted small" data-count role="status" aria-live="polite">{len(people)} people</p>
<div class="pcards" data-cards>{cards}</div>
<div class="empty" data-none hidden>No one matches these filters.</div>
</div></section>
<script src="/after.js" defer></script>"""
    return page(f"Raised after an enforcement action | {SITE_NAME}", body, path="/feed/",
                description="People named in a reviewed enforcement action who later raised money again, from SEC Form D filings.")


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
            pid, _verdict(confirmed.get(pid, [])),
        ]


def _verdict(acts):
    from .build_more import verdict
    return verdict(acts)


def layout_shards(entries, max_entries: int = 0) -> list[tuple[str, list]]:
    """Sort (key, entry) pairs by key and cut them into runs of about
    max_entries. Each shard is named by its first key; the browser finds the
    shards whose key range can hold a query by comparing against those names."""
    n = max_entries or SHARD_MAX_ENTRIES
    items = sorted(entries, key=lambda kv: kv[0])
    shards: list[tuple[str, list]] = []
    for i in range(0, len(items), n):
        chunk = items[i:i + n]
        shards.append((chunk[0][0] if i else "", [e for _, e in chunk]))
    return shards


def write_shard_dir(shards: list[tuple[str, list]], out) -> int:
    """Shards are written as 0.json, 1.json, ...; index.json lists their first keys."""
    out.mkdir(parents=True, exist_ok=True)
    for i, (_, items) in enumerate(shards):
        (out / f"{i}.json").write_text(json.dumps(items, separators=(",", ":")))
    (out / "index.json").write_text(json.dumps([k for k, _ in shards], separators=(",", ":")))
    return len(shards) + 1


def write_shards(entries) -> int:
    return write_shard_dir(layout_shards(entries), DIST / "search")


def company_key(name: str) -> str:
    """Search key for an issuer: upper case ASCII letters and digits, single
    spaces, without a leading "THE". The browser applies the same rule."""
    import unicodedata
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().upper()
    s = " ".join(re.sub(r"[^A-Z0-9 ]+", " ", s).split())
    return s[4:] if s.startswith("THE ") else s


def _cik(c) -> str:
    c = str(c or "").strip()
    return f"{int(c):010d}" if c.isdigit() else c


COMPANY_SOURCES = [
    ("D", "issuers", """SELECT i.cik, i.entityname, i.city, i.stateorcountry, s.filing_date
        FROM issuers i JOIN submission s ON s.accessionnumber = i.accessionnumber"""),
    ("C", "cf_issuer", """SELECT s.cik, i.nameofissuer, i.city, i.stateorcountry, s.filing_date
        FROM cf_issuer i JOIN cf_submission s ON s.accession_number = i.accession_number
        WHERE s.submission_type IN ('C', 'C/A')"""),
    ("A", "ra_issuer", """SELECT s.issuercik, i.issuername, a.city, a.stateorcountry, s.filing_date
        FROM ra_issuer i JOIN ra_submission s ON s.accession_number = i.accession_number
        LEFT JOIN ra_address a ON a.accession_number = i.accession_number
        WHERE s.submissiontype LIKE '1-A%'"""),
]


def company_entries(con, persons, records, confirmed) -> dict[str, list]:
    """One search entry per issuer CIK, from every Form D, Form C and Reg A
    offering that names it: [name, cik, place, filings, first year, last year,
    has page, people, flagged people, forms ("D", "C", "A")]."""
    latest: dict[str, tuple] = {}
    counts: Counter = Counter()
    years: dict[str, list] = {}
    forms: dict[str, set] = defaultdict(set)
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for form, table, sql in COMPANY_SOURCES:
        if table not in have:
            continue
        for cik, name, city, state, fdate in con.execute(sql):
            if not cik or not (name or "").strip():
                continue
            cik = _cik(cik)
            d = iso(fdate or "")
            counts[cik] += 1
            forms[cik].add(form)
            y = years.setdefault(cik, [d, d])
            y[0], y[1] = min(y[0], d), max(y[1], d)
            if cik not in latest or d >= latest[cik][0]:
                latest[cik] = (d, name.strip(), ", ".join(x for x in (_none(city), _none(state)) if x))
    people: dict[str, set] = defaultdict(set)
    for pid, recs in records.items():
        for r in recs:
            if r["cik"]:
                people[_cik(r["cik"])].add(pid)
    out = {}
    for cik, (_, name, place) in latest.items():
        ps = people.get(cik, set())
        out[cik] = [name, int(cik), place, counts[cik], years[cik][0][:4], years[cik][1][:4], 0,
                    len(ps), sum(1 for pid in ps if pid in confirmed), "".join(sorted(forms[cik], key="DCA".index))]
    return out


# ------------------------------------------------------------------ home

def weekly_bars(con) -> tuple[str, str, str, str]:
    """Filing counts per week (up to two years of data) or per quarter (longer)."""
    days = []
    for (d,) in con.execute("SELECT filing_date FROM submission"):
        s = iso(d or "")
        if len(s) == 10:
            days.append(date.fromisoformat(s))
    if not days:
        return "", "", "", "week"
    span = (max(days) - min(days)).days
    unit = "week" if span <= 731 else "quarter"
    buckets: Counter = Counter()
    for t in days:
        k = t - timedelta(days=t.weekday()) if unit == "week" else date(t.year, 3 * ((t.month - 1) // 3) + 1, 1)
        buckets[k] += 1
    keys = sorted(buckets)
    # Drop a partial last bucket so the chart doesn't end in a false dip.
    if len(keys) > 2 and buckets[keys[-1]] < 0.5 * buckets[keys[-2]]:
        keys = keys[:-1]
    top = max(buckets[k] for k in keys)

    def label(k):
        return f"Week of {k:%b %-d, %Y}" if unit == "week" else f"Q{(k.month - 1) // 3 + 1} {k.year}"
    delay = 12 if unit == "week" else 8
    bars = "".join(
        f'<div style="height:{100 * buckets[k] / top:.1f}%;transition-delay:{i * delay}ms" data-t="{label(k)}: {buckets[k]:,}"></div>'
        for i, k in enumerate(keys))
    fmt = "%b %Y" if unit == "week" else "%Y"
    axis = f"<span>{keys[0]:{fmt}}</span><span>{keys[len(keys) // 2]:{fmt}}</span><span>{keys[-1]:{fmt}}</span>"
    rng = f"{min(days):%b %Y} to {max(days):%b %Y}"
    return bars, axis, rng, unit


def funnel(con, decisions: dict) -> tuple[str, int]:
    name_hits = con.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
    flagged = con.execute("SELECT COUNT(*) FROM candidates WHERE status IN ('strong','review')").fetchone()[0]
    first_ok = sum(1 for d in decisions.values() if "second pass" in d.get("reviewer", ""))
    published = sum(1 for d in decisions.values() if d.get("decision") == "confirmed")
    rows = [("Name matches", name_hits), ("Flagged with more evidence", flagged),
            ("Passed the first review", first_ok), ("Passed both reviews", published)]
    top = max(name_hits, 1)
    html = "".join(
        f'<div class="row"><span>{label}</span><b>{v:,}</b>'
        f'<div class="bar"><i class="fill" style="width:{max(2, 100 * math.sqrt(v / top)):.1f}%;transition-delay:{i * 150}ms"></i></div></div>'
        for i, (label, v) in enumerate(rows))
    return html, flagged


def fill(template: str, subs: dict) -> str:
    html = (SITE / template).read_text()
    for k, v in subs.items():
        html = html.replace("{{" + k + "}}", v)
    return html


def common_subs(con, stats: dict) -> dict:
    bars, axis, rng, unit = weekly_bars(con)
    fun, flagged = funnel(con, load_decisions(con))
    first, last = con.execute("SELECT MIN(quarter), MAX(quarter) FROM submission").fetchone()
    years = (int(last[:4]) - int(first[:4]) + 1) if first else 1
    span_title = "A year of private raises." if years <= 2 else f"{years} years of private raises."
    kinds = dict(con.execute("SELECT kind, COUNT(*) FROM actions GROUP BY kind").fetchall())
    return {
        "NAV": NAV, "FOOTER": FOOTER, "BARS": bars, "AXIS": axis, "RANGE": escape(rng), "FUNNEL": fun,
        "UNIT": unit, "SPAN_TITLE": span_title, "START": escape(rng.split(" to ")[0]) if rng else "",
        "N_FILINGS": f"{stats['filings']:,}", "N_PEOPLE": f"{stats['people']:,}",
        "N_ACTIONS": f"{stats['actions']:,}", "N_LINKS": f"{stats['reviewed_matches']:,}",
        "N_CANDIDATES": f"{flagged:,}",
        "N_LR": f"{kinds.get('litigation', 0):,}", "N_AP": f"{kinds.get('admin', 0):,}", "N_TX": f"{kinds.get('tx', 0):,}", "N_CA": f"{kinds.get('ca', 0):,}",
    }


def home(con, stats: dict, feed: list[dict]) -> str:
    social = social_meta("Seriescheck: check the raise before you wire",
                         "Search anyone named in an SEC Form D fundraising notice. See their past raises and any SEC "
                         "action that was reviewed and linked to them.", "/")
    return bust(fill("_index.html", {**common_subs(con, stats), "FEED_ROWS": feed_rows(feed, 8), "SOCIAL": social}))



# ------------------------------------------------------------------ exports

def _csv(path, header: list[str], rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def write_exports(everyone: list[dict], feed: list[dict], with_pages: set[str], slugs: list[str],
                  issuer_pages: set[str], extra_paths: list[str] = ()) -> int:
    """CSV downloads, the RSS feed, the sitemap and robots.txt. Returns the number of files written."""
    def person_url(e):
        return f"{SITE_URL}/p/{e['slug']}/" if e["pid"] in with_pages else f"{SITE_URL}/person/?id={e['pid']}"

    _csv(DIST / "data" / "raised-after-an-action.csv",
         ["person", "page", "places", "first_reviewed_action", "action_date", "action_url", "action_type",
          "filings_after_action", "issuers_after_action", "total_sold_after_usd", "first_raise_after", "latest_raise",
          "years_to_next_raise", "action_label", "rule_506d_type_event"],
         ([e["name"], person_url(e), "; ".join(e["places"][:3]), e["acts"][0]["release_no"], e["acts"][0]["date"],
           e["acts"][0]["url"], kind_short(e["acts"][0]["kind"]),
           len(e["raises"]), "; ".join(dict.fromkeys(r["issuer"] for r in e["raises"] if r["issuer"])),
           f"{e['sold']:.0f}", e["raises"][0]["filed"], e["latest"], f"{e['gap']:.1f}",
           TYPE_LABELS.get((e["acts"][0].get("label") or {}).get("type"), ""),
           "yes" if any((a.get("label") or {}).get("rule_506d_type") for a in e["acts"]) else ""]
          for e in everyone if e["raises"]))
    _csv(DIST / "data" / "reviewed-links.csv",
         ["person", "page", "action", "action_date", "action_type", "action_title", "action_url", "link", "reason", "quote",
          "label", "outcome", "rule_506d_type_event", "rule_506d_note"],
         ([e["name"], person_url(e), a["release_no"], a["date"], kind_short(a["kind"]),
           a.get("title") or "", a["url"], a["decision"].get("link", ""), a["decision"].get("reason", ""),
           a["decision"].get("quote", ""), TYPE_LABELS.get((a.get("label") or {}).get("type"), ""),
           OUTCOME_LABELS.get((a.get("label") or {}).get("outcome"), ""),
           "yes" if (a.get("label") or {}).get("rule_506d_type") else "", (a.get("label") or {}).get("rule_506d_note", "")]
          for e in everyone for a in e["acts"]))

    built = datetime.now().strftime("%a, %d %b %Y 00:00:00 +0000")
    items = []
    for e in feed[:60]:
        when = datetime.fromisoformat(e["filed"]).strftime("%a, %d %b %Y 00:00:00 +0000")
        link = f"{SITE_URL}/p/{e['slug']}/"
        title = f"{e['name']} named on a Form D for {e['issuer']}" if e["issuer"] else f"{e['name']} named on a new Form D"
        desc = (f"Filed {e['filed']}, {e['gap']} years after enforcement action {e['action_no']} ({e['action_date']}). "
                f"A raise after an action is not by itself improper.")
        items.append(f"<item><title>{escape(title)}</title><link>{escape(link)}</link>"
                     f"<guid isPermaLink=\"false\">{escape(e['slug'] + '|' + e['filed'] + '|' + e['issuer'])}</guid>"
                     f"<pubDate>{when}</pubDate><description>{escape(desc)}</description></item>")
    (DIST / "feed.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
        f"<title>{SITE_NAME}: raised after an enforcement action</title><link>{SITE_URL}/feed/</link>"
        f'<atom:link href="{SITE_URL}/feed.xml" rel="self" type="application/rss+xml"/>'
        "<description>New SEC Form D filings that name someone linked to a reviewed enforcement action.</description>"
        f"<language>en-us</language><lastBuildDate>{built}</lastBuildDate>{''.join(items)}</channel></rss>\n")

    today = date.today().isoformat()
    urls = ["/", "/method/", "/feed/", *extra_paths] + [f"/p/{s}/" for s in slugs] + [f"/i/{int(c)}/" for c in sorted(issuer_pages)]
    (DIST / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + "".join(f"<url><loc>{escape(SITE_URL + u)}</loc><lastmod>{today}</lastmod></url>" for u in urls)
        + "</urlset>\n")
    (DIST / "robots.txt").write_text(f"User-agent: *\nAllow: /\nDisallow: /search/\nSitemap: {SITE_URL}/sitemap.xml\n")
    return 5


# ------------------------------------------------------------------ main

def main() -> None:
    con = db()
    offering, confirmed, n_actions = load(con)
    persons, records = person_rows(con)

    if DIST.exists():
        shutil.rmtree(DIST)
    # Files starting with "_" and ending in .html are templates, not pages.
    shutil.copytree(SITE, DIST, ignore=lambda d, names: [n for n in names if n.startswith("_") and n.endswith(".html")])
    files = sum(1 for p in DIST.rglob("*") if p.is_file())

    ranked = sorted(
        (pid for pid, p in persons.items() if pid in confirmed or p["n_issuers"] >= MIN_ISSUERS_FOR_PAGE),
        key=lambda pid: (pid not in confirmed, -persons[pid]["n_issuers"], persons[pid]["name"]))
    with_pages = set(ranked[:MAX_PERSON_PAGES])

    issuers: dict[str, dict] = {}
    for pid in with_pages:
        for r in records[pid]:
            if r["cik"]:
                entry = issuers.setdefault(r["cik"], {"name": r["issuer"], "people": {}})
                entry["people"][pid] = (persons[pid], pid in confirmed)

    from . import build_more as M
    recipients = load_recipients(con)
    rec_actions = load_recipient_actions(con)
    everyone = after_people(persons, records, confirmed, offering)
    files += M.person_buckets(persons, records, confirmed, offering, with_pages)
    files += M.company_buckets(con, persons, records, confirmed, offering, recipients, rec_actions, with_pages)
    files += M.shell_pages()
    files += M.person_rss(persons, records, confirmed, with_pages)
    list_paths = M.list_pages(con, persons, records, confirmed, offering, with_pages, everyone, recipients, rec_actions,
                              load_decisions(con))
    files += len(list_paths)
    shard_files = write_shards(shard_entries(persons, records, with_pages, confirmed))
    companies = company_entries(con, persons, records, confirmed)
    co_shards = layout_shards(((company_key(e[0]), e) for e in companies.values() if company_key(e[0])), CO_SHARD_MAX)
    print(f"company search: {len(companies)} issuers in {len(co_shards)} shards")
    files += shard_files + len(co_shards) + 1
    budget = MAX_FILES - files - len(with_pages) - 20
    ranked_issuers = sorted(issuers.items(), key=lambda kv: (
        not any(f for _, f in kv[1]["people"].values()), -len(kv[1]["people"])))
    issuer_pages = {cik for cik, _ in ranked_issuers[:max(budget, 0)]}
    for cik in issuer_pages:
        if _cik(cik) in companies:
            companies[_cik(cik)][6] = 1
    write_shard_dir(co_shards, DIST / "search" / "co")

    by_acc: dict[str, list[str]] = defaultdict(list)
    for pid, recs in records.items():
        for r in recs:
            by_acc[r["accessionnumber"]].append(pid)
    for pid in with_pages:
        p = persons[pid]
        d = DIST / "p" / p["slug"]
        d.mkdir(parents=True)
        (d / "index.html").write_text(person_page(
            p, records[pid], confirmed.get(pid, []), offering, issuer_pages,
            co_html=coraisers_block(pid, records[pid], by_acc, persons, confirmed, with_pages),
            rec_html=recipients_block(records[pid], recipients, offering, rec_actions)))
    for cik, info in ranked_issuers[:max(budget, 0)]:
        d = DIST / "i" / str(int(cik))
        d.mkdir(parents=True)
        (d / "index.html").write_text(issuer_page(cik, info["name"], list(info["people"].values())))

    feed = []
    for pid, acts in confirmed.items():
        p = persons.get(pid)
        if not p:
            continue
        first = anchor_action(acts)
        if not first:
            continue
        for r in records[pid]:
            if r["filing_date"] > first["date"]:
                gap = (datetime.fromisoformat(r["filing_date"]) - datetime.fromisoformat(first["date"])).days / 365.25
                feed.append({"filed": r["filing_date"], "slug": p["slug"], "name": p["name"], "gap": f"{gap:.1f}",
                             "issuer": r["issuer"] or "", "action_date": first["date"],
                             "action_url": first["url"], "action_no": first["release_no"]})
    feed.sort(key=lambda e: e["filed"], reverse=True)
    (DIST / "feed").mkdir()
    (DIST / "feed" / "index.html").write_text(feed_page(everyone))
    write_exports(everyone, feed, with_pages, sorted(persons[pid]["slug"] for pid in with_pages), issuer_pages, list_paths)
    (DIST / "404.html").write_text(page(f"Not found | {SITE_NAME}", """<section class="page-head"><div class="wrap">
<span class="label">404</span><h1 class="h-l" style="margin-top:18px">Page not found.</h1>
<p class="lede">This page may have moved when the data was rebuilt. <a href="/#top">Search by name</a> instead.</p></div></section>"""))

    stats = {
        "people": len(persons), "person_pages": len(with_pages),
        "issuer_pages": len(issuer_pages),
        "reviewed_matches": sum(len(v) for v in confirmed.values()),
        "people_with_matches": len(confirmed),
        "actions": n_actions,
        "filings": con.execute("SELECT COUNT(*) FROM submission").fetchone()[0],
        "quarters": list(con.execute("SELECT MIN(quarter), MAX(quarter) FROM submission").fetchone()),
        "built": date.today().isoformat(),
    }
    (DIST / "stats.json").write_text(json.dumps(stats))
    (DIST / "index.html").write_text(home(con, stats, feed))
    (DIST / "method").mkdir()
    (DIST / "method" / "index.html").write_text(
        page(f"Method | {SITE_NAME}", fill("_method.html", common_subs(con, stats)), path="/method/",
             description="How Seriescheck groups Form D filings into people and links them to SEC actions."))
    total = sum(1 for p in DIST.rglob("*") if p.is_file())
    print(json.dumps({**stats, "files": total}))
    if total > 20_000:
        raise SystemExit(f"{total} files is over Cloudflare's free-plan limit of 20,000")


if __name__ == "__main__":
    main()
