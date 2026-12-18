# 2026-12-17 - Stale-flag names, and stopping the repo growth

Two changes, both about the hourly run telling the truth and staying affordable.

## 1. A failing source is no longer called stale when its data is fresh

`prescreen.py` flagged a row when its source was in `ERROR` **or** the row had
not been read for more than `STALE_HOURS` (24), and then named the flag after
the row's age. So a board that failed its poll 18 hours after a good read
produced `STALE_SOURCE_18h`: a flag that says the row is 18 hours stale when
the threshold for that claim is 24.

Measured on the 00:34 UTC run: 3 rows (PayPal, Workday) carried
`STALE_SOURCE_18h` at 17.9 hours.

Now:

- `STALE_SOURCE_<age>` only when the row really is older than `STALE_HOURS`.
- `SOURCE_ERROR` when the last poll of the row's source failed but the row is
  younger than that. Same warning, no false age.

Neither flag excludes a row; both stay ranked. Counts are unchanged (167 stale
rows of 385 on the same queue, 156 of them Workday).

## 2. Hourly commits carry status, not copies of the data

Each hourly commit was adding about 143MB:

| File | Per commit | What it is |
| --- | --- | --- |
| `docs-data/health.json` | ~60MB | status summary **plus a full copy of both discovery queues** (`agency_discovery.queue`, 20,264 rows; `supplemental_discovery.queue`, 3,055 rows) |
| `state/state.json.gz` | ~58MB | collector state: job baseline, breaker, agency dedupe |
| `docs-data/raw-irish-queue.json` | ~24MB | the raw Irish queue |
| `docs-data/shortlist.json` | ~0.9MB | the ranked shortlist |

`scripts/slim_health.py` now writes the published `health.json` without the two
embedded queues, replacing each with `queue_rows` and `queue_included: false`.
Every receipt, count, flag and coverage note is kept, and the full summary
stays in the run's own `out/health.json`. Published size: about 0.3MB.

Collector state moves to the Actions cache (`actions/cache/restore` before the
run, `actions/cache/save` after it, rolling `collector-state-` keys) and is no
longer committed. Nothing outside the collector reads it. The last committed
`state/state.json.gz` stays in the tree as a seed if the cache is ever evicted.

Tracked `__pycache__/*.pyc` files are removed and ignored; they changed on
every run and added a little to every commit.

## 3. Workable boards that list one row per country can complete

workable:crown-global had failed every poll since 26 Nov (213 in a row, last
success 21 days ago) on "Incomplete pagination", and no amount of retrying
could clear it: the live widget returns 21 rows for 17 shortcodes, one row per
(job, country), and the full-list proof rejected any repeated stable id.

Normalization already merged those rows (`_merge_dupes`: locations joined, Irish
match if any location is Irish), so only the proof was wrong. Repeats are now
accepted for Workable when every repeat group matches on everything except
`country`, `city`, `state` and `locations`, at least one row in the group names a
country, and the repeats are a minority of the board (a replayed page duplicates
every row and still fails closed). Verified against the live board:
COMPLETE_EXPLICIT, 17 records, 8 of them Irish.

## 4. A failed poll now says why it failed

Every INCOMPLETE pagination verdict raised "further page indicated", including a
board with no continuation metadata whose rows repeated their own ids. Receipts
now carry `pagination_reason`, and the failure text names the real condition
(continuation field, missing stable id, duplicate ids, unexpected envelope).

rippling:rippling is still failing its poll (98 in a row, last success 21 days
ago) and returns COMPLETE_EXPLICIT from an ordinary IP, so the runner is
receiving something different. Its next receipt will say what. Its proof was
deliberately left as it was rather than loosened to make it pass.

## 5. The published queue carries no advert text

`docs-data/raw-irish-queue.json` is 24MB an hour, and 20.4MB of that is
`description`. The published copy now drops it and adds `description_chars` and
`description_included: false`; every other field is kept, and the run's own
`out/` copy keeps the text for the JD gates.

Checked before doing it: the jobs site at jobs.chinmaykadli.com is a static Apps
Script export (chinmaykadli/Portfolio `jobs/index.html`) with no fetch call and
no reference to these files; nothing in this repo reads the published queue's
text; and the delivery path reads `shortlist.json`, which never carried
descriptions. Published size: about 3.7MB.

After all of this an hourly commit is about 4MB, down from about 143MB.

Tests: `python -m unittest discover -s tests` and `python -m unittest
test_descriptions` pass.

## 6. An empty board no longer looks healthy

Five sources were reporting `OK_ZERO` while returning zero rows from the
provider itself: lever:pipedrive, smartrecruiters:ServiceNow, gem:biorender,
hirehive:medical-supply-ltd, hirehive:irish-college-of-gps. In the health file
they looked like every other source.

`ingest.source_status` now separates the cases. `EMPTY_FROM_PROVIDER` means the
provider returned no rows at all; `OK_ZERO` now means the provider returned rows
and normalization kept none. Every receipt carries `provider_rows` next to
`postings_fetched`, and `empty_from_provider_sources` lists the empty boards by
name. Checked on 17 Dec: Pipedrive's Lever token is valid and the board is
empty (their own board sits behind a 401 and is JS-rendered, so there is no
public feed to re-point to); ServiceNow's SmartRecruiters token is valid and the
whole board holds one posting, in Italy. Neither is a broken token, and no
source was removed.

## 7. Correction, 18 Dec: the discovery queues belong in the published health file

Section 2 replaced `agency_discovery.queue` and `supplemental_discovery.queue`
with row counts. That broke a real reader: the semantic triage pass reads those
two arrays out of `docs-data/health.json`, and from the 17 Dec 01:42 publish it
was reading nothing, which is why the 17:37 payload looked like two empty
queues.

The published copy keeps both queues now, with every row and every field, and
drops only each row's `description`, replaced by `description_chars` and
`description_included: false`. That is 60MB down to about 17MB an hour rather
than 0.15MB, and it is the price of the triage input. The advert text is still
one fetch away at `job_url`, and the run's own `out/health.json` keeps it.

If the triage ever moves to reading the queue files directly, or can work from
lane candidates only, the published health file can shrink again; that is a
decision about the reader, not about this repo.
