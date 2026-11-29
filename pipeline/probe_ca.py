"""Probe the California DFPI site for enforcement orders, using only paths its
robots.txt allows for general user agents (no search-query or facet URLs).
Saves samples to probe_ca/ for the data-probe-ca branch.
"""
from __future__ import annotations

import json
import re
import time
import urllib.request
from pathlib import Path

from .common import ROOT

OUT = ROOT / "probe_ca"
UA = "Mozilla/5.0 (compatible; Seriescheck research tool)"
PAGES = {
    "sitemap.xml": "https://dfpi.ca.gov/sitemap.xml",
    "sitemap_index.xml": "https://dfpi.ca.gov/sitemap_index.xml",
    "summary_by_month.html": "https://dfpi.ca.gov/rules-enforcement/summary-of-actions-and-orders-listed-by-month/",
    "key_oct_2026.html": "https://dfpi.ca.gov/alert/key-enforcement-actions-october-2026/",
    "actions_and_orders.html": "https://dfpi.ca.gov/rules-enforcement/actions_and_orders/",
    "wp_types.json": "https://dfpi.ca.gov/wp-json/wp/v2/types",
    "wp_root.json": "https://dfpi.ca.gov/wp-json/",
}


def get(url: str) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()[:4000]
    except Exception as e:  # noqa: BLE001
        return 0, str(e).encode()


def main() -> None:
    OUT.mkdir(exist_ok=True)
    report = {}
    for name, url in PAGES.items():
        code, body = get(url)
        report[name] = {"url": url, "status": code, "bytes": len(body)}
        (OUT / name).write_bytes(body[:3_000_000])
        time.sleep(2)
    # follow sub-sitemaps whose names look relevant
    subs = []
    for name in ("sitemap.xml", "sitemap_index.xml"):
        subs += re.findall(r"<loc>([^<]+)</loc>", (OUT / name).read_text("utf-8", "replace"))
    report["sub_sitemaps"] = subs[:200]
    for u in subs:
        if re.search(r"order|action|enforce|alert|attachment|post", u, re.I) and u.endswith(".xml"):
            code, body = get(u)
            fname = "sm_" + re.sub(r"[^A-Za-z0-9]+", "_", u.split("/")[-1])
            (OUT / fname).write_bytes(body[:3_000_000])
            report[fname] = {"url": u, "status": code, "bytes": len(body),
                             "locs": len(re.findall(rb"<loc>", body))}
            time.sleep(2)
    (OUT / "report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1)[:6000])


if __name__ == "__main__":
    main()
