# Extract DFPI monthly enforcement summaries from local text files

Do not fetch anything from the web. Your group file (t0..t5) lists text files in the txt/ folder here. Each is a
DFPI monthly summary PDF converted with `pdftotext -layout`, so the tables appear as fixed-width columns:
SUBJECT | ACTION | VIOLATIONS & CHARGING SECTIONS | CASE SUMMARY (older months have no CASE SUMMARY column).
Rows are separated by blank lines; a row's cells wrap over several lines within their column, and a row can
continue across a page break (page numbers and repeated header lines appear in between: drop those).
Read each file fully (use the Read tool in parts if it is long) and reconstruct every row carefully,
keeping each column's wrapped text together. ca/urls.tsv on the data-ca branch maps each month to its PDF URL ("pdf" field).
The month label is the "Month YYYY" line at the top of the file. Sections are under "ENFORCEMENT ACTIONS" and
"NON-ENFORCEMENT ACTIONS" headings where present; otherwise use "enforcement" for orders, accusations,
citations and desist and refrain orders, and "non-enforcement" for consent orders granting licenses.

For EVERY table row (all industries, not only securities) write one JSON line to the output file named in your task, with:
- "month": the month label from your file, e.g. "October 2026"
- "pdf": the PDF URL
- "section": "enforcement" or "non-enforcement"
- "subjects": list of respondent names exactly as written, one per person or company, without cities
- "places": list of "City, State" strings from the subject cell, as written
- "action": the action cell text, cleaned of run-together words but otherwise as written
- "date": the date of the action in ISO form YYYY-MM-DD (from the action cell; if several, the first)
- "violations": the violations & charging sections cell text
- "summary": the case summary cell text, as written (empty string if empty)
- "securities": true if the matter is under the Corporate Securities Law or about securities, broker-dealers,
  investment advisers or commodity advisers (Corporations Code sections 25000-25707 or 29500+); false for escrow,
  lending, mortgage, franchise (31000+), debt collection, money transmission, consumer finance and the like.

Copy text faithfully: names, places and summaries are later quoted on a public site and checked by a second
reviewer, so never paraphrase, never invent, and keep typos from the source. Write the output file with a python script
(json.dumps per line) so the JSON is valid; append each month as you go so progress is not lost.
At the end report: files done, rows written, rows with securities true, and any URL that failed.
