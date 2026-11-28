"""Download the SEC's lists of litigation releases and administrative
proceedings, and split each one's respondent line into named parties.

Each listing page holds 100 rows: date, respondent line, release number, and
links to the release page and its PDFs. Only the listing pages are fetched
(about 310 requests for the full history). Release texts are fetched later and
only for releases that might match someone in Form D.

Usage:
    python -m pipeline.fetch_actions            # new rows only
    python -m pipeline.fetch_actions --full     # every page
"""
from __future__ import annotations

import argparse
import html as htmlmod
import re
from urllib.parse import urljoin

from .common import fetch, state_db, looks_like_entity, name_tokens

BASE = "https://www.sec.gov"
SOURCES = {
    "litigation": f"{BASE}/enforcement-litigation/litigation-releases",
    "admin": f"{BASE}/enforcement-litigation/administrative-proceedings",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS actions (
  action_id TEXT PRIMARY KEY,      -- kind:release number
  kind TEXT, release_no TEXT, date TEXT, respondents TEXT,
  url TEXT, file_number TEXT, documents TEXT
);
CREATE TABLE IF NOT EXISTS action_parties (
  action_id TEXT, party TEXT, is_entity INTEGER, confidence TEXT,
  PRIMARY KEY (action_id, party)
);
"""


def text_of(fragment: str) -> str:
    return re.sub(r"\s+", " ", htmlmod.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def parse_listing(page_html: str, kind: str) -> list[dict]:
    rows = []
    for chunk in page_html.split('<tr class="pr-list-page-row">')[1:]:
        chunk = chunk.split("</tr>")[0]
        date = re.search(r'<time datetime="(\d{4}-\d\d-\d\d)', chunk)
        resp = re.search(r"release-view__respondents'?\"?>(.*?)</div>", chunk, re.S)
        rel = re.search(r"Release No\.</span>\s*<span[^>]*>(.*?)</span>", chunk, re.S)
        fileno = re.search(r"File Number:?</span>\s*<span[^>]*>(.*?)</span>", chunk, re.S)
        if not (date and resp and rel):
            continue
        links = re.findall(r"""href=['"]([^'"]+)['"][^>]*>(.*?)</a>""", chunk, re.S)
        url = urljoin(BASE, links[0][0]) if links else ""
        docs = [f"{text_of(t)}|{urljoin(BASE, h)}" for h, t in links[1:]]
        release_no = text_of(rel.group(1))
        rows.append({
            "action_id": f"{kind}:{release_no}",
            "kind": kind,
            "release_no": release_no,
            "date": date.group(1),
            "respondents": text_of(resp.group(1)),
            "url": url,
            "file_number": text_of(fileno.group(1)) if fileno else "",
            "documents": "\n".join(docs),
        })
    return rows


# Commas that belong inside an entity name ("Acme, Inc.") are protected
# before splitting the respondent line on commas.
_ENTITY_COMMA = re.compile(
    r",\s*(?=(?:Inc|LLC|L\.L\.C|Ltd|L\.P|LP|Corp|Co|N\.A|PLLC|LLP|S\.A|AG|PLC|"
    r"Jr|Sr|II|III|IV|Esq|CPA)\b\.?)", re.I)
_DROP = re.compile(r"\b(et al\.?|and others|securities and exchange commission v\.?|sec v\.?|"
                   r"in the matter of|relief defendants?|defendants?|respondents?)(?=\W|$)", re.I)


def split_parties(line: str) -> list[tuple[str, bool, str]]:
    """Split a respondent line into (name, is_entity, confidence).

    confidence is 'clean' when a piece reads as one full name, and 'shared' when
    a lone first name borrowed the surname of the next piece
    ("Douglas and Joshua Dalton"). Shared pieces are never published without a
    reviewed release text.
    """
    line = _DROP.sub(" ", line)
    line = re.sub(r"\(.*?\)", " ", line)          # drop "(formerly ...)" asides
    line = _ENTITY_COMMA.sub(" ", line)
    pieces: list[str] = []
    for part in line.split(";"):
        for sub in re.split(r",\s*and\s+|\s+and\s+|,", part):
            sub = sub.strip(" .,")
            # "Jane Roe, as Administrator of the Estate of John Roe" -> keep Jane Roe only
            if sub and not re.match(r"(as|d/b/a|f/k/a|a/k/a)\b", sub, re.I):
                pieces.append(sub)
    out: list[tuple[str, bool, str]] = []
    for i, piece in enumerate(pieces):
        entity = looks_like_entity(piece) or "&" in piece
        toks = name_tokens(piece)
        if not entity and len(toks) == 1:
            nxt = name_tokens(pieces[i + 1]) if i + 1 < len(pieces) else []
            if len(nxt) >= 2 and not looks_like_entity(pieces[i + 1]):
                out.append((f"{piece} {pieces[i + 1].split()[-1]}", False, "shared"))
            continue
        if toks:
            out.append((piece, entity, "clean"))
    return out


def save(con, rows: list[dict]) -> int:
    new = 0
    for r in rows:
        cur = con.execute(
            "INSERT OR IGNORE INTO actions VALUES (:action_id,:kind,:release_no,:date,"
            ":respondents,:url,:file_number,:documents)", r)
        new += cur.rowcount
        for name, is_entity, conf in split_parties(r["respondents"]):
            con.execute("INSERT OR IGNORE INTO action_parties VALUES (?,?,?,?)",
                        (r["action_id"], name, int(is_entity), conf))
    return new


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--max-pages", type=int, default=400)
    args = ap.parse_args(argv)
    con = state_db()
    con.executescript(SCHEMA)
    for kind, url in SOURCES.items():
        total = 0
        for page in range(args.max_pages):
            rows = parse_listing(fetch(f"{url}?page={page}").decode("utf-8", "replace"), kind)
            if not rows:
                break
            new = save(con, rows)
            con.commit()
            total += new
            if new == 0 and not args.full:
                break
        print(f"{kind}: {total} new releases")


if __name__ == "__main__":
    main()
