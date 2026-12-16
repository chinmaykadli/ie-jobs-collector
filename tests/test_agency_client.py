import unittest
import urllib.error
from unittest.mock import patch
import supplemental_discovery as SD


class _Resp:
    def __init__(self, body, code=200):
        self._b, self._c = body, code
        self.status = code
    def read(self, *a): return self._b
    def getcode(self): return self._c
    def __enter__(self): return self
    def __exit__(self, *a): return False


def urlopen_factory(robots, page, seen=None):
    def _open(req, timeout=None):
        url = req.full_url
        if seen is not None:
            seen.append(req)
        if url.endswith('/robots.txt'):
            if isinstance(robots, Exception):
                raise robots
            return _Resp(robots)
        if isinstance(page, Exception):
            raise page
        return _Resp(page)
    return _open


class RobotsTest(unittest.TestCase):
    def setUp(self):
        self.sleep = patch.object(SD.time, 'sleep', lambda *_: None)
        self.sleep.start()

    def tearDown(self):
        self.sleep.stop()

    def test_missing_robots_allows_crawl(self):
        # stafflinerecruit.com returns 404 for robots.txt; that is permission.
        err = urllib.error.HTTPError('https://x.ie/robots.txt', 404, 'Not Found', {}, None)
        with patch.object(SD.R, 'urlopen', urlopen_factory(err, b'<urlset/>')):
            body, code = SD.Client().get('https://x.ie/sitemap.xml', xml=True)
        self.assertEqual(code, 200)
        self.assertIn('urlset', body)

    def test_robots_transport_error_still_defers(self):
        with patch.object(SD.R, 'urlopen', urlopen_factory(TimeoutError('timed out'), b'')):
            with self.assertRaises(ValueError) as ctx:
                SD.Client().get('https://x.ie/sitemap.xml', xml=True)
        self.assertIn('Robots unavailable', str(ctx.exception))

    def test_robots_disallow_is_respected(self):
        robots = b'User-agent: *\nDisallow: /sitemap.xml\n'
        with patch.object(SD.R, 'urlopen', urlopen_factory(robots, b'<urlset/>')):
            with self.assertRaises(ValueError) as ctx:
                SD.Client().get('https://x.ie/sitemap.xml', xml=True)
        self.assertIn('disallows', str(ctx.exception))


class HtmlBodyTest(unittest.TestCase):
    def setUp(self):
        patch.object(SD.time, 'sleep', lambda *_: None).start()

    def tearDown(self):
        patch.stopall()

    def test_html_challenge_is_reported_as_blocked(self):
        page = b'<!DOCTYPE html><html><body>Just a moment...</body></html>'
        with patch.object(SD.R, 'urlopen', urlopen_factory(b'', page)):
            with self.assertRaises(ValueError) as ctx:
                SD.Client().get('https://x.ie/sitemap_index.xml', xml=True)
        self.assertIn('BLOCKED_HTML_NOT_SITEMAP', str(ctx.exception))

    def test_html_page_allowed_when_not_expecting_xml(self):
        page = b'<!DOCTYPE html><html><body>jobs</body></html>'
        with patch.object(SD.R, 'urlopen', urlopen_factory(b'', page)):
            body, _ = SD.Client().get('https://x.ie/jobs', xml=False)
        self.assertIn('jobs', body)

    def test_headers_identify_the_bot_and_ask_for_xml(self):
        seen = []
        with patch.object(SD.R, 'urlopen', urlopen_factory(b'', b'<urlset/>', seen)):
            SD.Client().get('https://x.ie/sitemap.xml', xml=True)
        page_req = [r for r in seen if r.full_url.endswith('sitemap.xml')][0]
        headers = {k.lower(): v for k, v in page_req.header_items()}
        self.assertTrue(headers['user-agent'].startswith('Mozilla/5.0 (compatible; PersonalJobFeedResearch'))
        self.assertIn('application/xml', headers['accept'])


if __name__ == '__main__':
    unittest.main()
