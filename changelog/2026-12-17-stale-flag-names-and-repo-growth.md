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

Not changed here: `docs-data/raw-irish-queue.json` still publishes in full,
about 24MB an hour, of which 85% is JD text.

Tests: `python -m unittest discover -s tests` and `python -m unittest
test_descriptions` pass.
