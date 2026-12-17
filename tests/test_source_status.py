import tempfile
import unittest
import unittest.mock

import ingest

GREENHOUSE = {'ats': 'greenhouse', 'token': 't', 'company': 'T',
              'url': 'https://boards-api.greenhouse.io/v1/boards/t/jobs?content=true'}


class SourceStatusTest(unittest.TestCase):
    def test_an_empty_provider_is_named_as_such(self):
        self.assertEqual(ingest.source_status([], 0, False), 'EMPTY_FROM_PROVIDER')

    def test_rows_that_kept_nothing_stay_ok_zero(self):
        self.assertEqual(ingest.source_status([], 3, False), 'OK_ZERO')

    def test_an_unknown_provider_count_falls_back_to_ok_zero(self):
        self.assertEqual(ingest.source_status([], None, False), 'OK_ZERO')

    def test_rows_present_is_ok_nonempty(self):
        self.assertEqual(ingest.source_status([{'key': 'a'}], 1, False), 'OK_NONEMPTY')

    def test_a_partial_source_wins_over_an_empty_board(self):
        self.assertEqual(ingest.source_status([], 0, True), 'DEGRADED_PARTIAL')

    def test_receipt_and_summary_name_the_empty_board(self):
        with unittest.mock.patch.object(ingest, 'desc_enricher', None):
            with tempfile.TemporaryDirectory() as d:
                h = ingest.ingest([GREENHOUSE], d,
                                  fetcher=lambda _: {'jobs': [], 'meta': {'total': 0}})
        receipt = h['source_health'][0]
        self.assertEqual(receipt['status'], 'EMPTY_FROM_PROVIDER')
        self.assertEqual(receipt['provider_rows'], 0)
        self.assertEqual(h['empty_from_provider_sources'], ['greenhouse:t'])


if __name__ == '__main__':
    unittest.main()
