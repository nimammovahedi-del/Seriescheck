"""Download the SEC's quarterly Form D data sets, and the crowdfunding
(Form C) and Regulation A data sets, which share the same layout.

The SEC posts one zip per quarter on its "Form D Data Sets" page. Rather than
hard-code the file URLs, this script reads that page and collects every link
that ends in .zip, so a change in the SEC's URL layout shows up as a clear
"no links found" error instead of silent 404s.

Usage:
    python -m pipeline.fetch_formd --since 2025q1
    python -m pipeline.fetch_formd --quarters 2024q3 2024q4
    python -m pipeline.fetch_formd --kind cf          # crowdfunding, every quarter
    python -m pipeline.fetch_formd --kind rega        # Regulation A, every quarter
"""
from __future__ import annotations

import argparse
import re
import sys
from urllib.parse import urljoin

from .common import RAW, fetch

KINDS = {
    "formd": ("d", ["https://www.sec.gov/data-research/sec-markets-data/form-d-data-sets",
                    "https://www.sec.gov/dera/data/form-d-data-sets"]),
    "cf": ("cf", ["https://www.sec.gov/data-research/sec-markets-data/crowdfunding-offerings-data-sets"]),
    "rega": ("rega", ["https://www.sec.gov/data-research/sec-markets-data/regulation-data-sets"]),
}
INDEX_URLS = KINDS["formd"][1]
QUARTER_RE = re.compile(r"(20\d\d)[_-]?q([1-4])", re.I)


def list_zip_links(index_urls: list[str] = INDEX_URLS) -> dict[str, str]:
    """Map '2024q3' -> absolute zip URL."""
    last_error = None
    for index in index_urls:
        try:
            html = fetch(index).decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            continue
        links: dict[str, str] = {}
        for href in re.findall(r'href="([^"]+\.zip)"', html, re.I):
            m = QUARTER_RE.search(href)
            if m:
                links[f"{m.group(1)}q{m.group(2)}"] = urljoin(index, href)
        if links:
            return links
    raise SystemExit(f"No zip links found on {index_urls[0]} ({last_error})")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", help="first quarter to fetch, e.g. 2025q1")
    ap.add_argument("--quarters", nargs="*", help="exact quarters to fetch")
    ap.add_argument("--force", action="store_true", help="re-download existing files")
    ap.add_argument("--kind", choices=sorted(KINDS), default="formd")
    args = ap.parse_args(argv)

    suffix, index_urls = KINDS[args.kind]
    links = list_zip_links(index_urls)
    print(f"SEC lists {len(links)} quarters: {min(links)} to {max(links)}")
    wanted = sorted(links)
    if args.quarters:
        wanted = [q.lower() for q in args.quarters if q.lower() in links]
    elif args.since:
        wanted = [q for q in wanted if q >= args.since.lower()]

    out = RAW / args.kind
    out.mkdir(parents=True, exist_ok=True)
    for q in wanted:
        dest = out / f"{q}_{suffix}.zip"
        # The current quarter's file is replaced as the SEC adds filings, so
        # always refresh the newest one.
        if dest.exists() and not args.force and q != max(links):
            print(f"{q}: have it")
            continue
        print(f"{q}: downloading {links[q]}")
        data = fetch(links[q])
        if not data.startswith(b"PK"):
            sys.exit(f"{q}: response is not a zip file ({data[:80]!r})")
        dest.write_bytes(data)
        print(f"{q}: {len(data) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
