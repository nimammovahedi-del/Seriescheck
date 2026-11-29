"""Download new DFPI monthly enforcement summary PDFs, and nothing else.

Nima approved (2026-11-29) reading DFPI's monthly "Summary of Enforcement
Actions" PDFs, and asked for new months to be added on their own. DFPI's
robots.txt opts out of AI crawlers, so this never crawls the site or reads its
index pages: it tries the few file names DFPI uses for a month's summary and
keeps the first that is a PDF.

Only the last four months are tried. Months already in sources/ca_dfpi.jsonl or in --dir are skipped. Each new PDF is
saved with its pdftotext -layout text, and its URL is listed in --dir/urls.tsv.

Usage:
    python -m pipeline.fetch_ca_summaries --dir ca
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
import urllib.request
from datetime import date
from pathlib import Path

from .common import ROOT

BASE = "https://dfpi.ca.gov/wp-content/uploads"
UA = "Mozilla/5.0 (compatible; Seriescheck research tool)"
MONTHS = ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST",
          "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER"]
SOURCE = ROOT / "sources" / "ca_dfpi.jsonl"


def add_months(y: int, m: int, k: int) -> tuple[int, int]:
    n = y * 12 + (m - 1) + k
    return n // 12, n % 12 + 1


def candidates(y: int, m: int) -> list[str]:
    name = f"Summary-of-Enforcement-Actions-{MONTHS[m - 1]}-{y}"
    out = []
    for k in (1, 2, 3):
        uy, um = add_months(y, m, k)
        for pre in ("", "sites/337/"):
            for suffix in ("", "-PDF"):
                out.append(f"{BASE}/{pre}{uy}/{um:02d}/{name}{suffix}.pdf")
    return out


def get_pdf(url: str) -> bytes | None:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/pdf"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read()
    except Exception:  # noqa: BLE001
        return None
    return body if body[:5] == b"%PDF-" else None


def done_months(outdir: Path) -> set[tuple[int, int]]:
    have = set()
    if SOURCE.exists():
        for line in SOURCE.read_text().splitlines():
            if line.strip():
                label = json.loads(line).get("month", "")
                parts = label.split()
                if len(parts) == 2 and parts[0].upper() in MONTHS:
                    have.add((int(parts[1]), MONTHS.index(parts[0].upper()) + 1))
    for p in outdir.glob("Summary-of-Enforcement-Actions-*.pdf"):
        bits = p.stem.replace("-PDF", "").split("-")
        if bits[-2] in MONTHS:
            have.add((int(bits[-1]), MONTHS.index(bits[-2]) + 1))
    return have


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="ca")
    args = ap.parse_args(argv)
    outdir = Path(args.dir)
    outdir.mkdir(parents=True, exist_ok=True)
    have = done_months(outdir)
    today = date.today()
    # look back four months: DFPI posts a summary one to three months after the month ends
    y, m = add_months(today.year, today.month, -4)
    new = []
    while (y, m) < (today.year, today.month):
        if (y, m) not in have:
            for url in candidates(y, m):
                body = get_pdf(url)
                time.sleep(3)
                if body:
                    pdf = outdir / url.rsplit("/", 1)[1]
                    pdf.write_bytes(body)
                    subprocess.run(["pdftotext", "-layout", str(pdf), str(pdf.with_suffix(".txt"))], check=False)
                    with (outdir / "urls.tsv").open("a") as fh:
                        fh.write(f"{MONTHS[m - 1].title()} {y}\t{url}\n")
                    new.append(f"{MONTHS[m - 1].title()} {y}")
                    break
        y, m = add_months(y, m, 1)
    print(f"ca summaries: {len(new)} new: {', '.join(new) or 'none'}")


if __name__ == "__main__":
    main()
