import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'scripts'))
import slim_health


SUMMARY = {
    'checked_at': '2026-12-17T00:29:03+00:00',
    'run_id': 'abc',
    'source_health': [{'source': 'greenhouse:intercom', 'status': 'OK_NONEMPTY'}],
    'degraded_sources': ['workday:pwc'],
    'agency_discovery': {
        'checked_at': '2026-12-17T00:29:03+00:00',
        'raw_discoveries': 20264,
        'source_health': [{'source': 'agency:irishjobs', 'status': 'OK_NONEMPTY'}],
        'queue': [{'company': 'Acme', 'title': 'Operations Analyst'} for _ in range(5)],
    },
    'supplemental_discovery': {'raw_discoveries': 3055, 'queue': [{'company': 'Beta'}]},
}


class SlimHealthTest(unittest.TestCase):
    def test_queue_rows_become_a_count(self):
        out = slim_health.slim(SUMMARY)
        self.assertEqual(out['agency_discovery']['queue_rows'], 5)
        self.assertFalse(out['agency_discovery']['queue_included'])
        self.assertNotIn('queue', out['agency_discovery'])
        self.assertEqual(out['supplemental_discovery']['queue_rows'], 1)

    def test_every_other_field_survives(self):
        out = slim_health.slim(SUMMARY)
        self.assertEqual(out['checked_at'], SUMMARY['checked_at'])
        self.assertEqual(out['source_health'], SUMMARY['source_health'])
        self.assertEqual(out['degraded_sources'], SUMMARY['degraded_sources'])
        self.assertEqual(out['agency_discovery']['raw_discoveries'], 20264)
        self.assertEqual(out['agency_discovery']['source_health'],
                         SUMMARY['agency_discovery']['source_health'])

    def test_the_input_summary_is_not_mutated(self):
        slim_health.slim(SUMMARY)
        self.assertEqual(len(SUMMARY['agency_discovery']['queue']), 5)

    def test_summaries_without_discovery_blocks_pass_through(self):
        self.assertEqual(slim_health.slim({'checked_at': 'x'}), {'checked_at': 'x'})

    def test_writes_a_smaller_published_file(self):
        with tempfile.TemporaryDirectory() as d:
            src = pathlib.Path(d) / 'health.json'
            dst = pathlib.Path(d) / 'docs' / 'health.json'
            src.write_text(json.dumps(SUMMARY))
            self.assertEqual(slim_health.main(['slim', str(src), str(dst)]), 0)
            published = json.loads(dst.read_text())
            self.assertNotIn('queue', published['agency_discovery'])
            self.assertLess(len(json.dumps(published)), len(json.dumps(SUMMARY)))


if __name__ == '__main__':
    unittest.main()
