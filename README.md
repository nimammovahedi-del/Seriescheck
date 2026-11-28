# Seriescheck

Seriescheck links the people named in SEC private-fundraising notices (Form D)
to public SEC enforcement records. It answers one question: has this founder or
promoter raised money before, and what does the public record show happened?

Status: early build. Nothing is published yet.

## How it works

1. `pipeline/fetch_formd.py` downloads the SEC's quarterly Form D data sets.
2. `pipeline/load_formd.py` loads them into a local SQLite file.
3. Person matching groups filings that name the same person.
4. SEC litigation releases and administrative proceedings are matched to those
   people. A match is only published when two or more details agree, and every
   claim links to the official record.
5. The site is built ahead of time as static files and served from Cloudflare.
   Visitors never touch a database, so there are no read limits to hit.

All data is free and public. There is no AI at runtime.
