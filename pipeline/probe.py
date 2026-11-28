"""Save small samples of each upstream source, so the parsers can be checked
against what the SEC actually serves today.

Writes to probe/: the Form D index page, the header and first rows of each
file in the newest Form D zip, and the first listing page of litigation
releases and administrative proceedings. All of it is public data.
"""
from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path

from .common import ROOT, fetch
from .fetch_formd import list_zip_links

OUT = ROOT / "probe"
PAGES = {
    "litigation_releases.html": "https://www.sec.gov/enforcement-litigation/litigation-releases",
    "admin_proceedings.html": "https://www.sec.gov/enforcement-litigation/administrative-proceedings",
    "litigation_releases_rss.xml": "https://www.sec.gov/enforcement-litigation/litigation-releases/rss",
}


def main() -> None:
    OUT.mkdir(exist_ok=True)
    report: dict = {}

    links = list_zip_links()
    report["formd_quarters"] = sorted(links)
    report["formd_urls_sample"] = [links[q] for q in sorted(links)[-3:]]
    newest = max(links)
    data = fetch(links[newest])
    report["formd_newest"] = {"quarter": newest, "bytes": len(data)}
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        report["formd_members"] = zf.namelist()
        for member in zf.namelist():
            if not member.lower().endswith((".tsv", ".txt", ".csv")):
                continue
            text = zf.read(member).decode("utf-8", "replace")
            rows = list(csv.reader(io.StringIO(text), delimiter="\t"))
            name = Path(member).name
            (OUT / f"formd_{name}.sample.tsv").write_text(
                "\n".join("\t".join(r) for r in rows[:6]))
            report.setdefault("formd_rowcounts", {})[name] = len(rows) - 1

    for fname, url in PAGES.items():
        try:
            body = fetch(url)
            (OUT / fname).write_bytes(body)
            report.setdefault("pages", {})[fname] = len(body)
        except Exception as exc:  # noqa: BLE001
            report.setdefault("pages", {})[fname] = f"ERROR {exc}"

    (OUT / "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
