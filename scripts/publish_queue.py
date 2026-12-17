"""Write the published raw queue without the advert text.

docs-data/raw-irish-queue.json was about 24MB an hour, and 20.4MB of that was
`description`: the full advert text of every Irish role. Nothing renders that
text from the published copy. The collector's own out/raw-irish-queue.json keeps
it, and the prescreen's JD gates run there, not here.

Each published row keeps every other field and gains `description_chars` and
`description_included: false`, so a reader can see that a JD exists and how long
it was without the file carrying every advert.

Usage:
  python3 scripts/publish_queue.py out/raw-irish-queue.json docs-data/raw-irish-queue.json
"""
import json
import pathlib
import sys


def slim_queue(queue):
    """Rows without their advert text, marked so a reader knows it is withheld."""
    published = []
    for row in queue:
        if not isinstance(row, dict):
            published.append(row)
            continue
        row = dict(row)
        text = row.pop('description', None)
        if isinstance(text, str):
            row['description_chars'] = len(text)
            row['description_included'] = False
        published.append(row)
    return published


def main(argv):
    if len(argv) != 3:
        print('usage: publish_queue.py <full queue.json> <published queue.json>',
              file=sys.stderr)
        return 2
    source, destination = pathlib.Path(argv[1]), pathlib.Path(argv[2])
    queue = json.loads(source.read_text())
    if not isinstance(queue, list):
        print('expected a top-level array of rows in %s' % source, file=sys.stderr)
        return 1
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(slim_queue(queue), ensure_ascii=False, indent=2))
    print('published %s (%d rows, %d bytes; advert text withheld)'
          % (destination, len(queue), destination.stat().st_size))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
