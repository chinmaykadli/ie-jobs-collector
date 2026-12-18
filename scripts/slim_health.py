"""Write the published health.json without the advert text in its queues.

The collector's health summary carries a copy of both discovery queues:
agency_discovery.queue (about 20,000 rows) and supplemental_discovery.queue
(about 3,000 rows). With the advert text inline, docs-data/health.json was about
60MB and grew the public repo by well over a gigabyte a day.

The published copy keeps both queues, every row and every field, and replaces
each row's `description` with `description_chars` and
`description_included: false`. The queues are what the semantic triage reads, so
they have to stay; the advert text is one fetch away at `job_url`. The full
summary with the text stays in out/health.json for the run itself.

Usage:
  python3 scripts/slim_health.py out/health.json docs-data/health.json
"""
import json
import pathlib
import sys

QUEUE_BLOCKS = ('agency_discovery', 'supplemental_discovery')


def slim_row(row):
    """One queue row without its advert text, marked so a reader knows."""
    if not isinstance(row, dict):
        return row
    row = dict(row)
    text = row.pop('description', None)
    if isinstance(text, str):
        row['description_chars'] = len(text)
        row['description_included'] = False
    # The triage filters fetched from unfetched rows on this field, and the
    # supplemental queue never carried it. Derive it from the text that was
    # there rather than leaving those rows with no signal at all.
    if 'description_state' not in row:
        row['description_state'] = 'PRESENT' if isinstance(text, str) and text.strip() else 'MISSING'
    return row


def slim(summary):
    """Return the summary with each embedded discovery queue kept, minus advert text."""
    published = dict(summary)
    for name in QUEUE_BLOCKS:
        block = published.get(name)
        if not isinstance(block, dict):
            continue
        block = dict(block)
        rows = block.get('queue')
        if isinstance(rows, list):
            block['queue'] = [slim_row(row) for row in rows]
            block['queue_rows'] = len(rows)
            block['queue_included'] = True
        published[name] = block
    return published


def main(argv):
    if len(argv) != 3:
        print('usage: slim_health.py <full health.json> <published health.json>',
              file=sys.stderr)
        return 2
    source, destination = pathlib.Path(argv[1]), pathlib.Path(argv[2])
    summary = json.loads(source.read_text())
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(slim(summary), ensure_ascii=False, indent=2))
    counts = ', '.join('%s=%d' % (name, len((summary.get(name) or {}).get('queue') or []))
                       for name in QUEUE_BLOCKS)
    print('published %s (%d bytes; queues kept without advert text: %s)'
          % (destination, destination.stat().st_size, counts))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
