"""Write the published health.json without the embedded discovery queues.

The collector's internal health summary carries a full copy of both discovery
queues: agency_discovery.queue (about 20,000 rows) and
supplemental_discovery.queue (about 3,000 rows). Committed every hour, that
made docs-data/health.json about 60MB and grew the public repo by well over a
gigabyte a day. The published copy keeps every receipt, count, flag and
coverage note, and replaces those two row lists with their row counts, so
docs-data/health.json stays a status document instead of a second copy of the
queue. The full summary stays in out/health.json for the run itself.

Usage:
  python3 scripts/slim_health.py out/health.json docs-data/health.json
"""
import json
import pathlib
import sys

QUEUE_BLOCKS = ('agency_discovery', 'supplemental_discovery')


def slim(summary):
    """Return the summary with each embedded discovery queue reduced to a count."""
    published = dict(summary)
    for name in QUEUE_BLOCKS:
        block = published.get(name)
        if not isinstance(block, dict):
            continue
        block = dict(block)
        rows = block.pop('queue', None)
        if isinstance(rows, list):
            block['queue_rows'] = len(rows)
            block['queue_included'] = False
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
    reduced = [name for name in QUEUE_BLOCKS if isinstance(summary.get(name), dict)]
    print('published %s (%d bytes; discovery queues reduced to counts: %s)'
          % (destination, destination.stat().st_size, ', '.join(reduced) or 'none'))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
