# Second review: check a first reviewer's "confirmed" decision

Each line is a pair that a first reviewer marked `confirmed`, with their `link`, `reason` and `quote`.
Your job is to catch mistakes. Use ONLY `release_excerpt` and the `documents` excerpts (passages from the SEC complaint or order). No web. Be stricter than the first reviewer.

Keep it `confirmed` only if ALL of these hold:
1. The `quote` really is about the same person named in `person_name` (not a relative, not a different
   person in the same case, not just a company name containing the surname).
2. The name is consistent: same first and last name; no conflicting middle name/initial.
3. The link is real:
   - `issuer`: the quote names a company/fund that is the same entity as one in `person_issuers` (same
     distinctive name; LLC/LP/Inc/fund numbers may differ). A shared generic word ("Capital", "Partners",
     "Ventures", "Holdings", "Group", "Fund") is not enough. The person must be connected to that company in
     the excerpt (officer, founder, controlled it, raised money through it, named with it as a defendant in the caption).
   - `city`: the quote says THIS person lives in / is based in / operates from a city that exactly matches a
     city in `person_places`, with a matching state. A court's location, the SEC office, or a company's
     location without the person tied to it does not count. For a city-only link with a very common name
     (e.g. John Smith, Brian Lee, Michael Johnson, David Kim) also require a matching middle initial or a
     business/role in the excerpt that fits the Form D issuers; otherwise `unsure`.
4. Nothing in the excerpts contradicts it: if the text says this person lives in a different city or state than every
   place in `person_places`, and the link is not an issuer link, answer `unsure`. A related but different entity
   (e.g. "Acme Securities" vs Form D issuer "Acme Fund LP" when the text does not tie the person to the fund) is
   not an issuer link: `unsure`.
5. The `reason` is accurate, neutral and checkable against the quote. If it overstates (e.g. says "convicted"
   when the excerpt says "alleged"), rewrite it accurately rather than rejecting.

Output one JSON line per input line, same order, to the output file you are given:
`{"key": "...", "decision": "confirmed|unsure|rejected", "reason": "<final reason, possibly rewritten>", "note": "<short why, if not confirmed>"}`

Texas orders (action_kind "tx") come from the Texas State Securities Board; the reason must say so, not "the SEC".

California orders (action_kind "ca") come from the California Department of Financial Protection and Innovation (DFPI) monthly summary of enforcement actions. The excerpt is that summary row: respondents | places | action and date | charging sections | case summary (often empty). The places belong to the row, not to one named respondent. Describe these as DFPI orders in the reason, never as SEC actions.
