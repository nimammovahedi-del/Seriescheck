# Review rules: does an SEC record describe the same person as the Form D entries?

Each input line is one candidate pair:
- `person_name`, `person_places`, `person_issuers`: how SEC Form D fundraising notices name this person, the
  city/state they gave, and the companies or funds whose notices list them.
- `action_respondents`, `action_date`, `release_excerpt`: an SEC litigation release or administrative
  proceeding that names someone with the same name.
- `documents`: passages from the full case documents (the SEC complaint, order or judgment), each with
  `label`, `url` and `excerpts`. Complaints usually say where each defendant lives and which companies
  they ran, so look here first. The release excerpt and these document excerpts are the only evidence you may
  use. Do not browse the web.

Decide for each pair: `confirmed`, `rejected` or `unsure`.

**confirmed** only if BOTH hold:
1. The name in the record is consistent with `person_name`: same first and last name, and no conflicting
   middle name or initial (a missing middle name is fine; "Scott" vs initial "S" is fine; "R." vs "S" is a conflict).
2. AND at least one strong link, stated in the excerpt itself:
   - **issuer**: the excerpt names a company or fund that is the same entity as one of `person_issuers`
     (same distinctive name; suffixes like LLC/LP/Inc and fund numbers can differ, e.g. "Acme Capital"
     vs "Acme Capital Fund II LP" is fine; a shared generic word such as "Capital" alone is not), OR
   - **city**: the excerpt says the person lives in, is based in, or runs a business in a city that exactly
     matches a city in `person_places` (same city, same state if a state is given).

A state alone, a role alone ("CEO", "promoter"), or an industry alone is NOT enough: use `unsure`.
If the excerpt places the person in a different city or state, gives a different middle name, a very
different age/era, or describes them as someone else: `rejected`.
If the excerpt is about a different person who merely appears in it, or the name only appears as part of a
company name: `rejected`. When in doubt: `unsure`. Only confirmed pairs are ever published, so be strict.

**quote**: for confirmed pairs, copy the shortest passage (under 300 characters) from `release_excerpt`
that shows the link. It must be an exact, character-for-character substring of one string in
`release_excerpt` or in a document's `excerpts`. Set `source` to "release" or to the document `url` it came from.

**reason**: one plain sentence a reader can check against the SEC record, naming the link, e.g.
"The SEC order says Jane Q. Doe of Boise, Idaho controlled Orchard Fund LP; Form D filings for Orchard Fund LP name Jane Q. Doe of Boise, ID."
Do not characterise guilt; describe what the record says ("the SEC alleged", "the order found", "settled").

Output: one JSON object per input line, in the same order, written to the output file you are given:
`{"key": "<key from input>", "decision": "confirmed|rejected|unsure", "link": "issuer|city|none", "reason": "...", "quote": "...", "source": "release|<document url>"}`
Use an empty quote for rejected/unsure. Write valid JSON Lines only.

Notes:
- `previously: "unsure"` means an earlier review saw only the short release; you now also have the case documents. Decide fresh.
- Work through every line. Write the output file with a script or by writing the JSON lines directly; one line per input line, same order, same `key`.
- Do not read any other files and do not browse the web.

Notes: work through every line, one output line per input line, same order, same key. Do not read other files or browse the web. Texas orders (action_kind "tx") are from the Texas State Securities Board, not the SEC; describe them as such in the reason.

California orders (action_kind "ca") come from the California Department of Financial Protection and Innovation (DFPI) monthly summary of enforcement actions. The excerpt is that summary row: respondents | places | action and date | charging sections | case summary (often empty). The places belong to the row, not to one named respondent. Describe these as DFPI orders in the reason, never as SEC actions.
