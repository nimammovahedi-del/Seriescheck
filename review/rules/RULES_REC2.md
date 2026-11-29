# Second review: broker or finder matched to an enforcement action

Each line is a pair a first reviewer marked `confirmed`: a firm or person paid to sell Form D offerings
(`recipient_name`, `recipient_crd`, `recipient_places`, `paid_on_issuers`) and an SEC action naming
`action_party`, with the first reviewer's `link`, `reason` and `quote`, plus the excerpts. Use only this text.
Be stricter than the first reviewer.

Keep `confirmed` only if:
1. The quote is about this party (not a different firm with a similar name, not a parent or affiliate unless the
   recipient's own legal name is the one in the text).
2. The link holds: the CRD number matches; or the text ties THIS party to a city in `recipient_places`; or the
   text names one of `paid_on_issuers` in connection with this party; or (firms) the full legal name matches and
   the text describes a broker-dealer or the same line of business, with nothing contradicting it.
3. A large city merely appearing in the text (e.g. the SEC's New York office, a court in Chicago) is not a link.
4. The reason is neutral and accurate ("the SEC alleged", "the order found", "settled"). Rewrite it if it overstates.

Output one JSON line per input line, same order:
`{"key": "...", "decision": "confirmed|unsure|rejected", "reason": "<final reason>", "note": "<why, if not confirmed>"}`
Do not read other files or browse the web.

California orders (action_kind "ca") come from the California Department of Financial Protection and Innovation (DFPI) monthly summary of enforcement actions. The excerpt is that summary row: respondents | places | action and date | charging sections | case summary (often empty). The places belong to the row, not to one named respondent. Describe these as DFPI orders in the reason, never as SEC actions.
