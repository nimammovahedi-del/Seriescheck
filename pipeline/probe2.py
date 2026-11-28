"""Probe the sources for round 3: crowdfunding and Reg A data sets, full SEC
case documents, and two state securities regulators. Saves small samples and
a report to probe2/ so parsers can be written against the real formats.

SEC requests use the SEC contact header (common.fetch). State sites get a
plain User-Agent with no contact address.
"""
from __future__ import annotations

import csv
import io
import json
import re
import urllib.request
import zipfile
from pathlib import Path

from .common import ROOT, fetch

OUT = ROOT / "probe2"
PLAIN_UA = "Mozilla/5.0 (compatible; Seriescheck research tool)"

SEC_PAGES = {
    "sec_markets_index.html": "https://www.sec.gov/data-research/sec-markets-data",
    "crowdfunding_index.html": "https://www.sec.gov/data-research/sec-markets-data/crowdfunding-offerings-data-sets",
    "rega_index.html": "https://www.sec.gov/data-research/sec-markets-data/regulation-a-data-sets",
    "lr_26683.html": "https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26683",
    "lr_26600.html": "https://www.sec.gov/enforcement-litigation/litigation-releases/lr-26600",
}
STATE_PAGES = {
    "tx_ssb_home.html": "https://www.ssb.texas.gov/",
    "tx_ssb_enforcement.html": "https://www.ssb.texas.gov/news-publications/enforcement-actions",
    "tx_ssb_orders.html": "https://www.ssb.texas.gov/enforcement/enforcement-actions",
    "ca_dfpi_home.html": "https://dfpi.ca.gov/",
    "ca_dfpi_enforcement.html": "https://dfpi.ca.gov/enforcement-actions/",
    "ca_dfpi_search.html": "https://dfpi.ca.gov/consumers/enforcement-actions/",
}


def plain_get(url: str) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": PLAIN_UA, "Accept": "text/html,*/*"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()[:4000]
    except Exception as e:  # noqa: BLE001
        return 0, str(e).encode()


def links(html: str, pattern: str) -> list[str]:
    return sorted({m for m in re.findall(r'href="([^"]+)"', html) if re.search(pattern, m, re.I)})[:80]


def sample_zip(url: str, prefix: str, report: dict) -> None:
    data = fetch(url)
    report[prefix] = {"url": url, "bytes": len(data)}
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        report[prefix]["members"] = zf.namelist()
        for member in zf.namelist():
            if not member.lower().endswith((".tsv", ".txt", ".csv")):
                continue
            text = zf.read(member).decode("utf-8", "replace")
            delim = "\t" if "\t" in text[:2000] else ","
            rows = list(csv.reader(io.StringIO(text), delimiter=delim))
            (OUT / f"{prefix}_{Path(member).name}.sample.tsv").write_text(
                "\n".join("\t".join(r) for r in rows[:6]))
            report[prefix].setdefault("rows", {})[Path(member).name] = len(rows) - 1


def main() -> None:
    OUT.mkdir(exist_ok=True)
    report: dict = {"sec": {}, "state": {}}
    pages: dict[str, str] = {}
    for fname, url in SEC_PAGES.items():
        try:
            body = fetch(url)
            (OUT / fname).write_bytes(body)
            pages[fname] = body.decode("utf-8", "replace")
            report["sec"][fname] = {"bytes": len(body)}
        except Exception as exc:  # noqa: BLE001
            report["sec"][fname] = {"error": str(exc)[:300]}
    for fname in ("sec_markets_index.html", "crowdfunding_index.html", "rega_index.html"):
        if fname in pages:
            report["sec"][fname]["zip_links"] = links(pages[fname], r"\.zip$")
            report["sec"][fname]["data_links"] = links(pages[fname], r"crowdfund|regulation-a|reg-a|rega")
    for fname in ("lr_26683.html", "lr_26600.html"):
        if fname in pages:
            report["sec"][fname]["doc_links"] = links(pages[fname], r"\.pdf$|complaint|/files/")

    for key, fname in (("crowdfunding", "crowdfunding_index.html"), ("rega", "rega_index.html")):
        zl = report["sec"].get(fname, {}).get("zip_links") or []
        if zl:
            url = zl[-1] if zl[-1].startswith("http") else "https://www.sec.gov" + zl[-1]
            try:
                sample_zip(url, key, report)
            except Exception as exc:  # noqa: BLE001
                report[key] = {"error": str(exc)[:300], "url": url}

    for fname, url in STATE_PAGES.items():
        status, body = plain_get(url)
        (OUT / fname).write_bytes(body[:600_000])
        html = body.decode("utf-8", "replace")
        report["state"][fname] = {"url": url, "status": status, "bytes": len(body),
                                  "links": links(html, r"enforce|order|action|\.pdf$")[:60]}

    (OUT / "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2)[:20000])


if __name__ == "__main__":
    main()
