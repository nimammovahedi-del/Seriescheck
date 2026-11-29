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
    "ea_sample.json": "https://dfpi.ca.gov/wp-json/wp/v2/enforcement_action?per_page=5",
    "ea_sample_head.txt": "https://dfpi.ca.gov/wp-json/wp/v2/enforcement_action?per_page=100&_fields=id",
    "categories.json": "https://dfpi.ca.gov/wp-json/wp/v2/categories?per_page=100",
    "categories2.json": "https://dfpi.ca.gov/wp-json/wp/v2/categories?per_page=100&page=2",
    "ea_page.html": "https://dfpi.ca.gov/enforcement_action/a-better-chance-services-inc/",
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
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                code, body, hdr = r.status, r.read(), dict(r.headers)
        except Exception as e:  # noqa: BLE001
            code, body, hdr = 0, str(e).encode(), {}
        report[name] = {"url": url, "status": code, "bytes": len(body),
                        "total": hdr.get("X-WP-Total"), "pages": hdr.get("X-WP-TotalPages")}
        (OUT / name).write_bytes(body[:3_000_000])
        time.sleep(2)
    (OUT / "report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
