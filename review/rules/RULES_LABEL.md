# Label an SEC action: type, outcome and Rule 506(d)-type events

Each line is one SEC action: `kind` (litigation = a civil case the SEC filed in federal court; admin = an
SEC administrative proceeding), `release_no`, `date`, `respondents`, `release_text` (the SEC's release) and
`documents` (start and end of the complaint, order or judgment). Use only this text.

For each action output:
- `type`: one of `civil_complaint` (the SEC filed or announced a lawsuit), `court_judgment` (a court entered
  a judgment or injunction, including a consent judgment), `cease_and_desist` (an SEC cease-and-desist order),
  `bar_or_suspension` (an SEC order barring or suspending someone from the securities industry, from penny stock
  offerings, or from appearing before the Commission), `trading_suspension`, `stop_order`, `dismissal_or_win`
  (the case was dismissed, or the defendant won), `criminal_parallel` (only a mention of a parallel criminal case), `other`.
  Pick the main thing this release announces.
- `outcome`: `alleged` (no resolution yet), `settled` (consented or agreed, usually without admitting or denying),
  `judgment_contested` (decided against the defendant after contest or default), `dismissed`, `other`.
- `relief`: list any of `injunction`, `cease_and_desist`, `industry_bar`, `penny_stock_bar`, `officer_director_bar`,
  `disgorgement`, `civil_penalty`, `conduct_based_injunction`, `asset_freeze`, `suspension_102e`. Empty if none.
- `rule_506d_type`: true if the text shows an event of the kind listed in Rule 506(d)(1) for some respondent:
  a court injunction or restraining order about securities; an SEC cease-and-desist order about scienter-based
  fraud or registration (Section 5); an SEC order barring, suspending or limiting someone in the securities
  industry; an SEC stop order or a Regulation A suspension; a criminal conviction about securities. False if the
  text shows only allegations or a complaint, or a dismissal. Unknown details: false.
- `rule_506d_note`: one short sentence naming the event, e.g. "Final judgment permanently enjoining X from
  violating Section 10(b), entered 2021-03-04." Empty when false.
- `summary`: one plain, neutral sentence on what the release says (who, what conduct alleged or found, outcome).

Never state that Rule 506(d) disqualification applied to any offering. You are only labelling the type of event.

Output one JSON line per input line, same order:
`{"action_id": "...", "type": "...", "outcome": "...", "relief": [...], "rule_506d_type": true|false, "rule_506d_note": "...", "summary": "..."}`

Notes: an SEC administrative proceeding release is usually the order itself, so `outcome` is often `settled`
("Respondent has submitted an Offer of Settlement", "without admitting or denying") and its sanctions appear
near the end ("IT IS HEREBY ORDERED"). A litigation release announcing a complaint is `civil_complaint` /
`alleged` unless it also reports a judgment. Work through every line, one output line per input line, same
order. Do not read other files or browse the web.

Texas State Securities Board orders (kind "tx") are state orders, not SEC: use type cease_and_desist or other as fits; rule_506d_type is true for a final state order that bars the person from securities, insurance or banking business or is based on fraud (Rule 506(d)(1)(iii)); emergency orders are not final unless the text says they became final.

California DFPI actions (kind "ca") are state actions from DFPI's monthly enforcement summary; release_text is that summary row (respondents | places | action and date | charging sections | case summary). Use type cease_and_desist for a desist and refrain order, bar_or_suspension for a bar or revocation, civil_complaint for an accusation or a court complaint, other for a settlement or consent order. outcome: alleged for an accusation or notice of intent, settled for a consent order or settlement agreement, otherwise other. rule_506d_type is true only for a final state order that bars the person from securities, insurance or banking business, or one based on fraudulent, manipulative or deceptive conduct (Rule 506(d)(1)(iii)); a desist and refrain order counts only if the row shows it is final and fraud-based. Accusations and notices of intent are false.
