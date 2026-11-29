# Check an action label

Each line is one SEC action (`release_text`, `documents`) plus a first reviewer's `label`. Use only this text.
Check the label against RULES_LABEL.md (same folder) and correct it where it is wrong. Pay most attention to
`rule_506d_type`:

- true only when the text shows an event of a kind listed in Rule 506(d)(1) for some respondent: a court
  injunction or restraining order about securities (including a consent judgment with an injunction); an SEC
  cease-and-desist order about scienter-based fraud or about registration under Section 5; an SEC order barring,
  suspending or limiting someone in the securities industry (this includes follow-on bars based on an earlier
  injunction, conviction or state action, and Rule 102(e) suspensions); an SEC stop order or a Regulation A
  suspension; a criminal conviction or guilty plea about securities.
- false when the text shows only allegations, a complaint, a pending or proposed settlement, a dismissal, an
  order whose terms are not shown, or a cease-and-desist order based only on negligence (Section 17(a)(2)/(3))
  or on reporting/books-and-records rules.
- `rule_506d_note` must name the event and, if shown, its date; empty when false.
- `summary` must be neutral: "the SEC alleged" for complaints; never say anyone was guilty unless the text says
  they were convicted or pleaded guilty.

Output one JSON line per input line, same order:
`{"action_id": "...", "type": "...", "outcome": "...", "relief": [...], "rule_506d_type": true|false, "rule_506d_note": "...", "summary": "...", "changed": true|false, "note": "<what you changed and why, or empty>"}`

Texas State Securities Board orders (kind "tx") are state orders, not SEC: use type cease_and_desist or other as fits; rule_506d_type is true for a final state order that bars the person from securities, insurance or banking business or is based on fraud (Rule 506(d)(1)(iii)); emergency orders are not final unless the text says they became final.

For Texas ("tx") and California DFPI ("ca") actions, apply the state rules in RULES_LABEL.md: rule_506d_type is true only for a final state order that bars the person from securities, insurance or banking business, or is based on fraudulent, manipulative or deceptive conduct.
