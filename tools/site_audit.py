"""Audit a built Seriescheck site folder (dist/) without a browser.

Checks links, assets, sitemap, RSS, CSV exports and search shards, and
replays the browser search logic in Python against real names, so search
misses show up as numbers. Writes a JSON report and prints a summary.

    python tools/site_audit.py dist audit/report.json
"""
from __future__ import annotations

import csv
import json
import random
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse

SITE = "https://seriescheck.pages.dev"
FILE_CAP = 20000          # Cloudflare free plan: files per deployment
FILE_SIZE_CAP = 25 << 20  # Cloudflare Pages: bytes per file


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs: list[tuple[str, str]] = []
        self.title = ""
        self._t = False
        self.ids: set[str] = set()
        self.desc = ""
        self.h1 = 0
        self.imgs_no_alt = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        for k in ("href", "src"):
            if a.get(k):
                self.refs.append((tag, a[k]))
        if tag == "title":
            self._t = True
        if tag == "meta" and a.get("name") == "description":
            self.desc = a.get("content") or ""
        if tag == "h1":
            self.h1 += 1
        if tag == "img" and "alt" not in a:
            self.imgs_no_alt += 1

    def handle_endtag(self, tag):
        if tag == "title":
            self._t = False

    def handle_data(self, data):
        if self._t:
            self.title += data


def resolve(dist: Path, path: str) -> Path | None:
    path = unquote(path.split("#")[0].split("?")[0])
    if not path.startswith("/"):
        return None
    p = dist / path.lstrip("/")
    for cand in (p, p / "index.html", Path(str(p) + ".html")):
        if cand.is_file():
            return cand
    return None


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().upper()
    return " ".join(re.sub(r"[^A-Z0-9 ]+", " ", s).split())


def co_key(s: str) -> str:
    k = norm(s)
    return k[4:] if k.startswith("THE ") else k


def shards_for(index: list[str], q: str, cap: int) -> list[int]:
    i = 0
    for k, v in enumerate(index):
        if v < q:
            i = k
        else:
            break
    out = [i]
    end = q + "￿"
    for k in range(i + 1, len(index)):
        if index[k] < end:
            out.append(k)
        else:
            break
    return out[:cap]


def main(dist: Path, out: Path) -> None:
    R: dict = {"problems": defaultdict(list), "stats": {}}
    count = Counter()
    totals = Counter()

    def prob(k, v):
        totals[k] += 1
        if len(R["problems"][k]) < 40:
            R["problems"][k].append(v)

    files = [p for p in dist.rglob("*") if p.is_file()]
    R["stats"]["files"] = len(files)
    R["stats"]["bytes"] = sum(p.stat().st_size for p in files)
    R["stats"]["file_cap_headroom"] = FILE_CAP - len(files)
    big = sorted(files, key=lambda p: -p.stat().st_size)[:8]
    R["stats"]["largest"] = [[str(p.relative_to(dist)), p.stat().st_size] for p in big]
    for p in files:
        if p.stat().st_size > FILE_SIZE_CAP:
            prob("file_over_25mb", str(p.relative_to(dist)))

    # ---------------------------------------------------------------- pages
    html_files = [p for p in files if p.suffix == ".html"]
    R["stats"]["html_pages"] = len(html_files)
    titles = Counter()
    page_bytes = []
    for p in html_files:
        text = p.read_text(errors="replace")
        page_bytes.append((p.stat().st_size, str(p.relative_to(dist))))
        lp = Links()
        lp.feed(text)
        rel = "/" + str(p.relative_to(dist))
        titles[lp.title.strip()] += 1
        if not lp.desc:
            prob("no_meta_description", rel)
        if lp.h1 != 1:
            prob("h1_count_not_1", f"{rel} ({lp.h1})")
        if lp.imgs_no_alt:
            prob("img_without_alt", rel)
        for bad in ("None", "nan", "NaN", "undefined", "null", "$-", "{{", "}}"):
            if re.search(r">[^<]*\b" + re.escape(bad) + r"\b[^<]*<", text) if bad.isalpha() else bad in text:
                prob(f"text_contains_{bad}", rel)
        for tag, ref in lp.refs:
            u = urlparse(ref)
            if u.scheme in ("http", "https"):
                if u.netloc.endswith("pages.dev") or u.netloc.endswith("workers.dev"):
                    prob("absolute_self_link", f"{rel} -> {ref}")
                count["external_links"] += 1
                continue
            if u.scheme in ("mailto", "data", "javascript", "tel") or ref.startswith("#"):
                if ref.startswith("#") and len(ref) > 1 and ref[1:] not in lp.ids:
                    prob("broken_fragment", f"{rel} -> {ref}")
                continue
            if ref.startswith("/?") or ref.startswith("/feed/?"):
                count["query_links"] += 1
                if " " in ref:
                    prob("unencoded_space_in_link", f"{rel} -> {ref}")
                continue
            count["internal_links"] += 1
            if not resolve(dist, ref):
                prob("broken_internal_link", f"{rel} -> {ref}")
    R["stats"]["duplicate_titles"] = [[t, n] for t, n in titles.most_common(10) if n > 1]
    page_bytes.sort(reverse=True)
    R["stats"]["heaviest_pages"] = page_bytes[:8]

    # -------------------------------------------------------------- sitemap
    sm = dist / "sitemap.xml"
    if sm.exists():
        locs = [e.text for e in ET.parse(sm).getroot().iter() if e.tag.endswith("loc")]
        R["stats"]["sitemap_urls"] = len(locs)
        for loc in locs:
            if not resolve(dist, urlparse(loc).path):
                prob("sitemap_url_missing", loc)
        pages_not_in_sitemap = [p for p in html_files if p.name == "index.html"
                                and f"{SITE}/{p.parent.relative_to(dist)}/".replace("/./", "/") not in set(locs)]
        R["stats"]["pages_not_in_sitemap"] = len(pages_not_in_sitemap)
    else:
        prob("no_sitemap", "")

    # ------------------------------------------------------------------ rss
    feed = dist / "feed.xml"
    if feed.exists():
        try:
            items = ET.parse(feed).getroot().findall(".//item")
            R["stats"]["rss_items"] = len(items)
            for it in items:
                link = (it.findtext("link") or "")
                if not resolve(dist, urlparse(link).path):
                    prob("rss_link_missing", link)
                if not it.findtext("pubDate"):
                    prob("rss_item_no_date", link)
        except ET.ParseError as e:
            prob("rss_parse_error", str(e))

    # ------------------------------------------------------------------ csv
    for c in sorted((dist / "data").glob("*.csv")):
        rows = list(csv.DictReader(c.open()))
        R["stats"][f"csv:{c.name}"] = len(rows)
        for r in rows:
            for k, v in r.items():
                if v and v.startswith(SITE) and not resolve(dist, urlparse(v).path):
                    prob("csv_page_missing", f"{c.name}: {v}")
                if v and v[:1] in "=+-@" and not re.match(r"^-?[\d.]+$", v):
                    prob("csv_formula_injection_risk", f"{c.name}: {k}={v[:40]}")

    # --------------------------------------------------------------- search
    idx = json.loads((dist / "search" / "index.json").read_text())
    R["stats"]["people_shards"] = len(idx)
    if idx != sorted(idx):
        prob("people_index_not_sorted", "")
    people = []
    sizes = []
    for i in range(len(idx)):
        f = dist / "search" / f"{i}.json"
        sizes.append(f.stat().st_size)
        rows = json.loads(f.read_text())
        for r in rows:
            people.append((i, r))
            if r[6] and not resolve(dist, f"/p/{r[6]}/"):
                prob("search_slug_without_page", r[6])
    R["stats"]["people_in_search"] = len(people)
    R["stats"]["people_shard_bytes_max"] = max(sizes)
    R["stats"]["people_shard_bytes_avg"] = sum(sizes) // len(sizes)

    shard_cache: dict[int, list] = {}

    def shard(i):
        if i not in shard_cache:
            shard_cache[i] = json.loads((dist / "search" / f"{i}.json").read_text())
        return shard_cache[i]

    def js_people_search(raw: str) -> list:
        toks = norm(raw).split()
        if len(toks) < 2:
            return []
        ids = []
        for t in (toks[-1], toks[0]):
            for s in shards_for(idx, t, 3):
                if s not in ids:
                    ids.append(s)
        rows = []
        for s in ids:
            for r in shard(s):
                hay = norm(r[0] + " " + " ".join(r[1])).split()
                if all(any(w.startswith(t) for w in hay) for t in toks):
                    rows.append(r)
        rows.sort(key=lambda r: (-r[8], -r[2]))
        return rows

    # Test 1: every person with a page, searched as "First Last" as typed on
    # the page, must appear in the first 40 results.
    random.seed(7)
    with_pages = [r for _, r in people if r[6]]
    sample = with_pages if len(with_pages) <= 1500 else random.sample(with_pages, 1500)
    miss, buried = 0, 0
    for r in sample:
        parts = norm(r[0]).split()
        if len(parts) < 2:
            continue
        q = f"{parts[0]} {parts[-1]}"
        res = js_people_search(q)
        pos = next((k for k, x in enumerate(res) if x[6] == r[6]), None)
        if pos is None:
            miss += 1
            prob("search_miss_first_last", f"{r[0]} (query '{q}')")
        elif pos >= 40:
            buried += 1
            prob("search_beyond_40", f"{r[0]} at {pos} (query '{q}')")
    R["stats"]["search_tested_people_with_pages"] = len(sample)
    R["stats"]["search_miss_first_last"] = miss
    R["stats"]["search_beyond_40"] = buried

    # Test 2: random people (no page needed), query = first + last word.
    sample2 = random.sample([r for _, r in people], min(3000, len(people)))
    miss2 = Counter()
    for r in sample2:
        parts = norm(r[0]).split()
        if len(parts) < 2:
            miss2["single_word_name"] += 1
            continue
        res = js_people_search(f"{parts[0]} {parts[-1]}")
        if not any(x is r or (x[0] == r[0] and x[2] == r[2] and x[4] == r[4]) for x in res):
            last = parts[-1]
            why = "suffix" if last in {"JR", "SR", "II", "III", "IV", "MD", "PHD", "ESQ", "CPA"} else "other"
            miss2[why] += 1
            if why == "suffix":
                prob("search_miss_suffix", r[0])
            else:
                prob("search_miss_other", r[0])
    R["stats"]["search_random_people_tested"] = len(sample2)
    R["stats"]["search_random_misses"] = dict(miss2)

    # Test 3: typo / nickname sensitivity on people with pages.
    nick = {"ROBERT": "BOB", "WILLIAM": "BILL", "RICHARD": "DICK", "JAMES": "JIM", "MICHAEL": "MIKE",
            "JOSEPH": "JOE", "THOMAS": "TOM", "CHRISTOPHER": "CHRIS", "DANIEL": "DAN", "STEVEN": "STEVE",
            "ELIZABETH": "LIZ", "KATHERINE": "KATE", "JONATHAN": "JON", "MATTHEW": "MATT", "ANTHONY": "TONY"}
    tried = hits = 0
    for r in with_pages:
        parts = norm(r[0]).split()
        if parts and parts[0] in nick and len(parts) > 1:
            tried += 1
            if any(x[6] == r[6] for x in js_people_search(f"{nick[parts[0]]} {parts[-1]}")):
                hits += 1
    R["stats"]["nickname_queries"] = [tried, hits]
    typo_tried = typo_hits = 0
    for r in with_pages[:400]:
        parts = norm(r[0]).split()
        if len(parts) > 1 and len(parts[-1]) > 4:
            last = parts[-1]
            typo = last[:2] + last[3] + last[2] + last[4:]
            typo_tried += 1
            if any(x[6] == r[6] for x in js_people_search(f"{parts[0]} {typo}")):
                typo_hits += 1
    R["stats"]["typo_queries"] = [typo_tried, typo_hits]

    # Company search: every issuer page must be found by its name.
    cidx = json.loads((dist / "search" / "co" / "index.json").read_text())
    R["stats"]["company_shards"] = len(cidx)
    cos = []
    for i in range(len(cidx)):
        cos.extend(json.loads((dist / "search" / "co" / f"{i}.json").read_text()))
    R["stats"]["companies_in_search"] = len(cos)
    co_cache: dict[int, list] = {}

    def co_search(raw):
        q = co_key(raw)
        rows = []
        for s in shards_for(cidx, q, 6):
            if s not in co_cache:
                co_cache[s] = json.loads((dist / "search" / "co" / f"{s}.json").read_text())
            rows += [r for r in co_cache[s] if co_key(r[0]).startswith(q)]
        rows.sort(key=lambda r: (-r[8], -r[6], -r[3]))
        return rows
    with_page = [r for r in cos if r[6]]
    cmiss = 0
    for r in random.sample(with_page, min(800, len(with_page))):
        if not resolve(dist, f"/i/{r[1]}/"):
            prob("company_haspage_but_missing", f"{r[0]} {r[1]}")
        res = co_search(r[0])[:40]
        if not any(x[1] == r[1] for x in res):
            cmiss += 1
            prob("company_search_miss_full_name", r[0])
    R["stats"]["company_full_name_misses"] = cmiss
    # Middle-word queries (e.g. "Capital Partners") find nothing by design: measure how often.
    mid = 0
    for r in random.sample(with_page, min(300, len(with_page))):
        w = co_key(r[0]).split()
        if len(w) > 1 and not any(x[1] == r[1] for x in co_search(w[1])):
            mid += 1
    R["stats"]["company_second_word_queries_missing"] = mid
    # Issuer pages linked from person pages vs in company search
    R["stats"]["issuer_pages"] = len(list((dist / "i").glob("*/index.html"))) if (dist / "i").exists() else 0
    R["stats"]["person_pages"] = len(list((dist / "p").glob("*/index.html"))) if (dist / "p").exists() else 0

    # People with a reviewed action but no page
    R["stats"]["flagged_people_without_page"] = sum(1 for _, r in people if r[8] and not r[6])

    R["problems"] = {k: v for k, v in R["problems"].items()}
    R["problem_counts"] = dict(totals)
    R["stats"]["link_counts"] = dict(count)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(R, indent=1, default=str))
    print(json.dumps({"stats": R["stats"], "problem_counts": R["problem_counts"]}, indent=1, default=str))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
