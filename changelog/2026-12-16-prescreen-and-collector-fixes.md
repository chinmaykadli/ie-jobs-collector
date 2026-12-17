# Pre-screen and collector fixes, 16 December 2026

Approved by Chinmay at 01:48 UTC on 16 Dec 2026 ("build it and ship it") after a
bug test of the pipeline. Audit finding that started it: the collector was
healthy (24 hourly runs a day, 2,079 active Irish roles, 52 new Irish roles on
15 Dec) but nothing ever screened its output, so all 2,649 queued roles were
still `NOT_REVIEWED` and the oldest was 54 days old. Code only; no source,
credential or delivery changes.

## 1. Deterministic pre-screen (`prescreen.py`)

The queue is now gated in code and written as a ranked daily shortlist
(`docs-data/shortlist.json` and `shortlist.md`, published by the hourly
workflow). Gates, first failure wins: Ireland location, title lane, out-of-level
titles, stated minimum years above 3, a stated EUR range topping out below
36,605, a JD demanding unrestricted/full working rights, and already-applied
roles (normalised company+title, or URL; the same company on a different role is
allowed, per the 4 Dec 2026 decision).

Nothing is dropped silently: every excluded row keeps a reason code and the
evidence that produced it, the counts reconcile to the queue size, and a missing
`applied.json` marks the shortlist `dedupe_state: APPLIED_LIST_MISSING` instead
of pretending the check ran. Flags do not exclude: `STALE_SOURCE`,
`SALARY_NOT_STATED`, `DEADLINE_NOT_STATED`, `LOCATION_UK_IRELAND_AMBIGUOUS`.

First run on the live queue: 2,649 in, 392 passed (195 tier 1, 197 tier 2),
570 remote review, 1,687 excluded (title not in lane 1,277, out of level 248,
years 137, work rights 24, salary floor 1). A pre-screen is not a fit verdict:
the full JD and the live apply route are still read before anything is built.

## 2. Workday rate limiting

30 Workday tenants shared one runner egress and tripped 429s: on 16 Dec 01:37,
28 sources were in BACKOFF and 2 in ERROR, with failure streaks of 68 (pwc,
accenture), 35 (citi) and 16 (stryker), and last successes between 1 and 16
days old. The same POST returns 200 from an ordinary IP, so the boards are fine
and the egress was being throttled.

- Rotation widened from every 3 hours to every 8 hours per board (`ROTATION_N`
  3 to 8), so about four boards are polled an hour instead of ten.
- Circuit breaker: the first Workday 429 in a run skips the remaining Workday
  boards for that run (`RATE_LIMITED_SKIPPED`), leaving their streaks untouched
  instead of deepening them. Non-Workday sources still run.
- Our own parking now caps at six hours instead of 24, because a 24h park turned
  a transient 429 into a board that never came back. A server `Retry-After` is
  still honoured in full.
- Retry times carry a deterministic per-source jitter, so retries stop landing
  on the same minute.
- `not_polled_this_run` lists the boards that were rotated or skipped, so a
  skipped board is never mistaken for a clean zero.

## 3. Rippling pagination

The board is documented as a single full list, but the completeness proof
required every repeated `uuid` to carry a distinct location label. Live payload
(16 Dec 2026, 770 rows, 436 distinct uuids): one uuid appears 20 times with
"New York, NY" listed twice. The proof failed, the source was parked as
INCOMPLETE and had not succeeded since 26 Nov (streak 97). Repeated labels are
now accepted as redundant rows; conflicting non-location payloads, missing ids
and empty labels still fail closed.

## 4. Agency and supplemental fetch

Ten of 29 agency sources errored on 16 Dec. Eight failed with an identical
`mismatched tag: line 93, column 2` on `sitemap_index.xml`, which is what an
HTML challenge page looks like when it is parsed as XML: all three tested
domains serve clean XML to an ordinary IP. Three more were deferred on a
robots.txt fetch.

- An HTML body where a sitemap was expected is now reported as
  `BLOCKED_HTML_NOT_SITEMAP` instead of an XML schema error, so the receipt says
  what happened.
- Robots 404/410 now allows the crawl: a missing robots file is permission.
  Transport errors still defer, because absence cannot be proven from a timeout.
  stafflinerecruit.com (robots.txt 301 to a 404) is covered by this.
- Requests now send a bot-identifying `Mozilla/5.0 (compatible; ...)` user agent
  with an explicit XML `Accept` header, the documented non-browser form, to
  reduce the chance of a WAF challenge on a public sitemap.

## 5. Deadline extraction

`ranking._month_num` resolved only full month names, so every abbreviated date
("16 Dec 2026", the common Irish form) parsed to None. All 2,649 queued roles
had an empty `application_deadline`. Abbreviations now resolve. The gain is
small and honest: only 18 of 2,649 employer descriptions carry a deadline cue at
all, and 2 resolve to a date after the fix.

## 6. Recruiting and talent titles vetoed

Two Recruiting Coordinator roles and a Talent Engagement Marketing Manager were
passing the lane gate on the word in their title. The veto now covers
`recruit\w*` and `talent`, so recruiter, recruitment, recruiting, talent
acquisition, talent partner and talent engagement are all caught by one rule.
Procurement sourcing is untouched: Strategic Sourcer and Associate Sourcing
Manager still pass, because supply chain sourcing is his lane.

## 7. Already-applied gate, published as hashes

The applications log arrived on 16 Dec (636 rows, 140 with a URL, 496 with
company plus title). The gate matches a URL, or a normalised company plus
title: legal suffixes and agency parentheticals are stripped ("Abrivia
(agency; client unnamed)" and "Analog Devices (ADI)" both reduce to the parent
name) and joining words are dropped, so "Process & Operations" matches
"Process and Operations". Company alone is never a match, because repeat
companies were re-allowed on 4 Dec.

This repository is public, and the applications log is personal history, so the
committed file holds SHA-256 hashes of those normalised keys only
(`applied-hashes.json`, 774 keys) and no employer names, titles or dates. The
gate behaves identically: the same run gives the same 385 passing roles and the
same 2 already-applied exclusions with the hash file as with the raw log.
`python3 prescreen.py --applied <raw log> --write-hashes applied-hashes.json`
regenerates it.

## 8. Stale-source flag with the age in it

Workday throttles the runner egress, so some boards go days between successful
polls while the collector keeps running normally everywhere else. A shortlist
row from a board last seen two weeks ago may be a closed posting, so any row
whose `last_seen_at` is more than 24 hours old now carries a flag that names the
age: `STALE_SOURCE_30h`, `STALE_SOURCE_15d`. The plain `STALE_SOURCE` still
appears when a source is in ERROR or the age is unknown, and the row also gets
`source_age_hours` and `last_seen_at` for machine reads. Flagged rows are still
ranked, not dropped: the reader sees how old the evidence is and decides.

First run on the live queue: 167 of 385 passing roles carry the flag, 156 of
them Workday, the oldest 21 days.
