import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'scripts'))
import publish_queue

ROWS = [
    {'company': 'Acme', 'title': 'Operations Analyst', 'job_url': 'https://x/1',
     'description': 'Full advert text ' * 40, 'description_state': 'PRESENT',
     'irish_location_match': True},
    {'company': 'Beta', 'title': 'Project Coordinator', 'job_url': 'https://x/2',
     'description': '', 'description_state': 'MISSING'},
]


class PublishQueueTest(unittest.TestCase):
    def test_advert_text_is_replaced_by_its_length(self):
        out = publish_queue.slim_queue(ROWS)
        self.assertNotIn('description', out[0])
        self.assertEqual(out[0]['description_chars'], len(ROWS[0]['description']))
        self.assertFalse(out[0]['description_included'])

    def test_every_other_field_survives(self):
        out = publish_queue.slim_queue(ROWS)
        for key in ('company', 'title', 'job_url', 'description_state',
                    'irish_location_match'):
            self.assertEqual(out[0][key], ROWS[0][key])

    def test_the_input_rows_are_not_mutated(self):
        publish_queue.slim_queue(ROWS)
        self.assertIn('description', ROWS[0])

    def test_a_row_without_text_keeps_its_shape(self):
        out = publish_queue.slim_queue([{'company': 'Gamma', 'title': 'Analyst'}])
        self.assertEqual(out[0], {'company': 'Gamma', 'title': 'Analyst'})

    def test_writes_a_smaller_published_file(self):
        with tempfile.TemporaryDirectory() as d:
            src = pathlib.Path(d) / 'queue.json'
            dst = pathlib.Path(d) / 'docs-data' / 'queue.json'
            src.write_text(json.dumps(ROWS))
            self.assertEqual(publish_queue.main(['publish', str(src), str(dst)]), 0)
            published = json.loads(dst.read_text())
            self.assertEqual(len(published), 2)
            self.assertLess(dst.stat().st_size, src.stat().st_size)

    def test_a_non_list_queue_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            src = pathlib.Path(d) / 'queue.json'
            dst = pathlib.Path(d) / 'out.json'
            src.write_text(json.dumps({'rows': []}))
            self.assertEqual(publish_queue.main(['publish', str(src), str(dst)]), 1)
            self.assertFalse(dst.exists())


if __name__ == '__main__':
    unittest.main()
