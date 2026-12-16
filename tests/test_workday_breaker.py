import json
import pathlib
import tempfile
import unittest
import urllib.error
from unittest.mock import patch
import ingest

WD = lambda token: {'ats': 'workday', 'token': token, 'company': token.title(),
                    'url': 'https://%s.wd1.myworkdayjobs.com/wday/cxs/%s/x/jobs' % (token, token)}
GH = {'ats': 'greenhouse', 'token': 'tines', 'company': 'Tines',
      'url': 'https://boards-api.greenhouse.io/v1/boards/tines/jobs?content=true'}


def boom_for(urls):
    def _open(req, timeout=None):
        url = req.full_url if hasattr(req, 'full_url') else req
        if any(u in url for u in urls):
            raise urllib.error.HTTPError(url, 429, 'Too Many Requests', {}, None)
        raise AssertionError('unexpected fetch ' + url)
    return _open


class WorkdayBreakerTest(unittest.TestCase):
    def run_feed(self, sources, opener):
        with tempfile.TemporaryDirectory() as d:
            with patch.object(ingest, 'desc_enricher', None, create=True), \
                 patch.object(ingest, 'ROTATION_N', 1), \
                 patch.object(ingest.time, 'sleep', lambda *_: None), \
                 patch.object(ingest.urllib.request, 'urlopen', opener):
                health = ingest.ingest(sources, d)
            state = json.loads((pathlib.Path(d) / 'state.json').read_text())
            return health, state

    def test_first_429_skips_the_rest_of_the_workday_boards(self):
        sources = [WD('pwc'), WD('citi'), WD('abbott')]
        health, state = self.run_feed(sources, boom_for(['pwc', 'citi', 'abbott']))
        receipts = health['source_health']
        self.assertEqual([r['status'] for r in receipts],
                         ['ERROR', 'RATE_LIMITED_SKIPPED', 'RATE_LIMITED_SKIPPED'])
        for token in ('citi', 'abbott'):
            self.assertNotIn('workday:' + token, state['sources'])

    def test_skipped_boards_are_listed_as_not_polled(self):
        health, _ = self.run_feed([WD('pwc'), WD('citi')], boom_for(['pwc']))
        self.assertIn('workday:citi', health['not_polled_this_run'])
        self.assertIn('workday:pwc', health['degraded_sources'])

    def test_non_workday_sources_still_run_after_a_workday_429(self):
        def opener(req, timeout=None):
            url = req.full_url if hasattr(req, 'full_url') else req
            if 'pwc' in url:
                raise urllib.error.HTTPError(url, 429, 'Too Many Requests', {}, None)
            if 'greenhouse' in url:
                raise urllib.error.HTTPError(url, 500, 'Server Error', {}, None)
            raise AssertionError('unexpected fetch ' + url)
        health, _ = self.run_feed([WD('pwc'), GH], opener)
        self.assertEqual(health['source_health'][1]['status'], 'ERROR')
        self.assertEqual(health['source_health'][1]['http_status'], 500)


if __name__ == '__main__':
    unittest.main()
