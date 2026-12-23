# Reviewing person-to-action links

Nothing links a person to an SEC action on the site until a decision for that
pair is in `decisions.jsonl` with `"decision": "confirmed"`.

## Where candidates come from

Each build writes `queue.jsonl` to the `review-queue` branch. One line per
candidate pair: the person's Form D name, places and issuers, the SEC action's
date, respondents and URL, and the evidence that made it a candidate.

## How a candidate is reviewed

A reviewer (a person, or a Claude agent working in batch) opens the SEC record
at `action_url` and answers: does the record describe the same person as the
Form D entries?

Confirm only when the record itself supports it with at least one of:

- the record names a company that the person was named on in Form D;
- the record gives a city or state that matches the person's Form D address,
  and the name, including any middle initial, matches;
- the record gives a role or business that matches the Form D filings.

A large city is weak evidence. When the city is one of the biggest in the
country and the name is a common one, also look for a company, role, age or
middle initial that ties the two together. If nothing does, choose `unsure`.

Reject when the record places the person elsewhere, gives a different middle
name, or describes a business with no link to the Form D issuers. When unsure,
choose `unsure`. Unsure pairs are never published.

## Decision format

Append one JSON object per line. The last line for a pair wins.

```json
{"person_id": "...", "action_id": "litigation:LR-26696", "decision": "confirmed",
 "reason": "Release names Zephyr Widgets Inc, which he signed Form D for in 2021, and says he lives in Austin, Texas.",
 "reviewer": "claude-sonnet batch 2026-11-28", "checked": "2026-11-28"}
```

`reason` is shown on the person's page, so write it as a plain sentence that a
reader can check against the SEC record.

## Two-reviewer rule

Every confirmed pair is checked twice. The first reviewer decides, and a
second reviewer (a different model or a person) checks the reason against the
record. A pair is only written as `confirmed` when both agree.
