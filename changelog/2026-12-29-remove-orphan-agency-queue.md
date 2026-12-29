# 2026-12-29 - Removed the orphaned docs-data/agency-queue.json

`docs-data/agency-queue.json` is deleted. It was the summary file of the old
agency feed, last written on 26 October 2026, and nothing in the current
collector references it: `agency_feed.py` no longer writes it, `ingest.py` does
not copy it, and the workflow never publishes it. It has been sitting in the
tree, frozen, ever since the agency lane moved into the hourly run.

It caused real damage while it sat there. It is dated 26 October, and its queue
list is empty, so a reader that picked it up instead of the health file
concluded twice that the collector was dark and its queues empty, while
`docs-data/health.json` was current and carrying 21,423 agency rows and 4,433
supplemental rows at the time.

Where the agency and supplemental rows actually live: `docs-data/health.json`,
under `agency_discovery.queue` and `supplemental_discovery.queue`, and the Irish
queue in `docs-data/raw-irish-queue.json`. The current health signal is
`health.json`'s `checked_at`, `run_id` and `fresh_until`.

Removing a published file is the same class of mistake as removing a published
field, so the check was done first: no reference to the path exists in the
source, the workflow, the README or the changelog.
