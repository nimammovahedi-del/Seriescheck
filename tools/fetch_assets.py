"""Download the stylesheets and scripts listed by capture.mjs into ref/files."""
import hashlib
import pathlib
import urllib.request

out = pathlib.Path("ref/files")
out.mkdir(parents=True, exist_ok=True)
urls = sorted({line.split("\t")[2] for line in pathlib.Path("ref/assets-desktop.tsv").read_text().splitlines()
               if line.count("\t") == 2 and line.split("\t")[0] in ("stylesheet", "script")})
for url in urls[:25]:
    name = url.split("?")[0].rsplit("/", 1)[-1] or "index"
    dest = out / f"{hashlib.md5(url.encode()).hexdigest()[:8]}-{name}"
    try:
        dest.write_bytes(urllib.request.urlopen(url, timeout=30).read())
    except Exception as exc:  # noqa: BLE001
        print("skip", url, exc)
