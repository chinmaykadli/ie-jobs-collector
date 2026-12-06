import unittest, urllib.error
from ingest import failure_backoff

class TestStreakBackoff(unittest.TestCase):
    def _err(self, retry_after=None):
        hdrs = {'Retry-After': retry_after} if retry_after else {}
        return urllib.error.HTTPError('u', 429, 'Too Many Requests', hdrs, None)

    def test_low_streak_keeps_base_delay(self):
        self.assertEqual(failure_backoff(Exception('x'), 'workday:pwc', 1), 3600)
        self.assertEqual(failure_backoff(Exception('x'), 'workday:pwc', 2), 3600)

    def test_streak_tiers_for_workday_and_rippling(self):
        e = Exception('x')
        self.assertEqual(failure_backoff(e, 'workday:pwc', 3), 6*3600)
        self.assertEqual(failure_backoff(e, 'rippling:rippling', 6), 12*3600)
        self.assertEqual(failure_backoff(e, 'workday:accenture', 10), 24*3600)
        self.assertEqual(failure_backoff(e, 'workday:pwc', 59), 24*3600)

    def test_retry_after_floor_preserved(self):
        self.assertEqual(failure_backoff(self._err('90000'), 'workday:pwc', 20), 90000)

    def test_non_workday_sources_unchanged(self):
        self.assertEqual(failure_backoff(Exception('x'), 'greenhouse:tines', 30), 3600)

if __name__ == '__main__':
    unittest.main()
