"""Download state securities regulators' enforcement orders.

Texas State Securities Board: the "Enforcement Actions: Administrative" list
(about ten orders a page, newest first). Each row gives a date, an order number
linking to the order PDF, and an "In the Matter of <respondents>: <order type>"
line. Rows are stored in the same actions table as SEC releases, with kind
"tx", so the same matching and the same two reviews apply. The order PDF is
the record text.

California's DFPI is not included: its robots.txt disallows automated access
to its enforcement search.

Usage:
    python -m pipeline.fetch_states            # new orders only
    python -m pipeline.fetch_states --full     # every page
"""
from __future__ import annotations

import argparse
import html as htmlmod
import re
import urllib.request
from datetime import datetime
from urllib.parse import urljoin

from .common import state_db
from .fetch_actions import SCHEMA, save

TX_BASE = "https://www.ssb.texas.gov"
TX_LIST = f"{TX_BASE}/news-publications/enforcement-actions-administrative"
# State sites get a plain User-Agent; the SEC contact address is only for sec.gov.
UA = "Mozilla/5.0 (compatible; Seriescheck research tool)"


def get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*",
                                               "Accept-Language": "en-US,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def text_of(fragment: str) -> str:
    return re.sub(r"\s+", " ", htmlmod.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def parse_tx(page_html: str) -> list[dict]:
    rows = []
    for chunk in page_html.split('<div class="views-row">')[1:]:
        date = re.search(r'news-date[^>]*>\s*([A-Za-z]{3,9})\.?\s+(\d{1,2})\s*<br\s*/?>\s*(\d{4})', chunk)
        link = re.search(r'<a href="([^"]+\.pdf)"[^>]*>\s*<span>\s*Order No\.\s*([^<]+?)\s*</span>', chunk, re.S)
        desc = re.search(r'field--name-field-description[^>]*>(.*?)</div>', chunk, re.S)
        if not (date and link and desc):
            continue
        text = text_of(desc.group(1))
        m = re.match(r"In the Matt?er of\s+(.*?)\s*:\s*(.*)$", text, re.I)
        if not m:
            continue
        try:
            when = datetime.strptime(f"{date.group(1)[:3]} {date.group(2)} {date.group(3)}", "%b %d %Y").date().isoformat()
        except ValueError:
            continue
        order_no = text_of(link.group(2))
        resp = re.sub(r"\s+a/?k/?a\s+[^,;]+", "", m.group(1), flags=re.I)
        resp = re.sub(r"^(the\s+)?[\w\s]*?(Registration|Application|License)\s+of\s+", "", resp, flags=re.I)
        rows.append({
            "action_id": f"tx:{order_no}", "kind": "tx", "release_no": order_no, "date": when,
            "respondents": resp.strip(), "url": urljoin(TX_BASE, link.group(1)),
            "file_number": "", "documents": f"{m.group(2).strip()}|{urljoin(TX_BASE, link.group(1))}",
        })
    return rows


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--max-pages", type=int, default=150)
    args = ap.parse_args(argv)
    con = state_db()
    con.executescript(SCHEMA)
    total = 0
    for page in range(args.max_pages):
        try:
            body = get(f"{TX_LIST}?page={page}")
        except Exception as exc:  # noqa: BLE001
            print(f"tx page {page}: {exc}")
            break
        rows = parse_tx(body)
        if not rows:
            if page == 0:
                print(f"tx page 0: no orders found in {len(body)} characters: {body[:400]!r}")
            break
        new = save(con, rows)
        con.commit()
        total += new
        if new == 0 and not args.full:
            break
    print(f"tx: {total} new orders")


if __name__ == "__main__":
    main()
