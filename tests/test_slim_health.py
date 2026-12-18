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
        'queue': [{'job_url': 'https://x/1', 'title': 'Operations Analyst',
                   'agency': 'sigmar.ie', 'review_state': 'NOT_REVIEWED',
                   'description': 'Advert text ' * 50} for _ in range(5)],
    },
    'supplemental_discovery': {'raw_discoveries': 3055,
                               'queue': [{'job_url': 'https://x/2', 'title': 'Analyst',
                                          'description': 'More text'}]},
}


class SlimHealthTest(unittest.TestCase):
    def test_the_queues_are_kept(self):
        out = slim_health.slim(SUMMARY)
        self.assertEqual(len(out['agency_discovery']['queue']), 5)
        self.assertTrue(out['agency_discovery']['queue_included'])
        self.assertEqual(out['agency_discovery']['queue_rows'], 5)
        self.assertEqual(len(out['supplemental_discovery']['queue']), 1)

    def test_only_the_advert_text_is_dropped(self):
        out = slim_health.slim(SUMMARY)
        row = out['agency_discovery']['queue'][0]
        self.assertNotIn('description', row)
        self.assertEqual(row['description_chars'],
                         len(SUMMARY['agency_discovery']['queue'][0]['description']))
        self.assertFalse(row['description_included'])
        for key in ('job_url', 'title', 'agency', 'review_state'):
            self.assertEqual(row[key], SUMMARY['agency_discovery']['queue'][0][key])

    def test_a_row_without_description_state_gets_one(self):
        # The supplemental queue never carried the field, and the triage needs it.
        out = slim_health.slim(SUMMARY)
        self.assertEqual(out['supplemental_discovery']['queue'][0]['description_state'], 'PRESENT')
        empty = slim_health.slim({'supplemental_discovery': {'queue': [{'job_url': 'https://x/3'}]}})
        self.assertEqual(empty['supplemental_discovery']['queue'][0]['description_state'], 'MISSING')

    def test_an_existing_description_state_is_left_alone(self):
        summary = {'agency_discovery': {'queue': [{'job_url': 'https://x/4',
                                                   'description': 'text',
                                                   'description_state': 'MISSING'}]}}
        out = slim_health.slim(summary)
        self.assertEqual(out['agency_discovery']['queue'][0]['description_state'], 'MISSING')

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
        self.assertIn('description', SUMMARY['agency_discovery']['queue'][0])

    def test_summaries_without_discovery_blocks_pass_through(self):
        self.assertEqual(slim_health.slim({'checked_at': 'x'}), {'checked_at': 'x'})

    def test_writes_a_smaller_published_file(self):
        with tempfile.TemporaryDirectory() as d:
            src = pathlib.Path(d) / 'health.json'
            dst = pathlib.Path(d) / 'docs' / 'health.json'
            src.write_text(json.dumps(SUMMARY))
            self.assertEqual(slim_health.main(['slim', str(src), str(dst)]), 0)
            published = json.loads(dst.read_text())
            self.assertEqual(len(published['agency_discovery']['queue']), 5)
            self.assertNotIn('description', published['agency_discovery']['queue'][0])
            self.assertLess(len(json.dumps(published)), len(json.dumps(SUMMARY)))


if __name__ == '__main__':
    unittest.main()
