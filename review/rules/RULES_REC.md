# Review rules: is a broker or finder from Form D the same as a party to an SEC action?

Form D filings name firms and people who were paid to sell an offering ("sales compensation recipients"),
often with a CRD number (FINRA's registration ID). Each input line pairs one such recipient with an SEC
action whose party list has a matching name.

Fields: `recipient_name`, `recipient_crd`, `recipient_bd` (the broker-dealer they are associated with),
`recipient_places`, `paid_on_issuers` (offerings they were paid on); `action_party`, `action_respondents`,
`action_date`, `action_kind`, `release_excerpt`, `documents` (passages from the complaint or order).
Use only this text. Do not browse the web.

Decide `confirmed`, `rejected` or `unsure`.

**confirmed** only if the excerpts show it is the same firm or person, through at least one of:
- **crd**: the text gives a CRD number equal to `recipient_crd`;
- **place**: the text places the firm or person in a city that matches one in `recipient_places`;
- **issuer**: the text names one of `paid_on_issuers` (same distinctive name) in connection with this party;
- **firm identity** (firms only): the text describes the party as a registered broker-dealer or a firm whose
  full legal name is the same as `recipient_name` (not only the same core word) AND nothing in the text
  contradicts it (a different city, a different line of business such as a bank or a manufacturer).

A name match alone is not enough. Two firms often share a core word ("Summit", "Sterling"): if the text does
not tie the party to the recipient, answer `unsure`. If the text places the party elsewhere or describes a
different kind of business, `rejected`.

**quote**: for confirmed, the shortest exact substring (under 300 characters) of `release_excerpt` or of a
document's `excerpts` that shows the link. **reason**: one neutral sentence a reader can check, e.g.
"The SEC order names Examplefirm Securities LLC, a broker-dealer in Denver, Colorado; Form D filings name
Examplefirm Securities LLC (CRD 123456) of Denver, CO as paid to sell offerings." Describe what the record says
("the SEC alleged", "the order found", "settled"), never guilt.

Output one JSON line per input line, same order:
`{"key": "...", "decision": "confirmed|rejected|unsure", "link": "crd|place|issuer|firm|none", "reason": "...", "quote": "...", "source": "release|<document url>"}`

Notes: work through every line, one output line per input line, same order, same key. Do not read other files or browse the web. A big city name (New York, Chicago) appearing somewhere in the text is not a place link unless the text ties this firm or person to it.

California orders (action_kind "ca") come from the California Department of Financial Protection and Innovation (DFPI) monthly summary of enforcement actions. The excerpt is that summary row: respondents | places | action and date | charging sections | case summary (often empty). The places belong to the row, not to one named respondent. Describe these as DFPI orders in the reason, never as SEC actions.
