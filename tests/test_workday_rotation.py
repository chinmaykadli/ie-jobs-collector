import json, pathlib, tempfile, unittest
from datetime import datetime, timezone
from unittest.mock import patch
import ingest, ats_extra

S = {'ats':'workday','token':'accenture','company':'Accenture','url':'https://accenture.wd103.myworkdayjobs.com/wday/cxs/accenture/AccentureCareers/jobs'}
G = {'ats':'workable','token':'workabletest','company':'WorkableTest','url':'https://apply.workable.com/api/v3/accounts/workabletest/jobs'}

def job(i): return {'title':'Operations Analyst','bulletFields':[str(i),'Dublin'],'locationsText':'Dublin, Ireland','externalPath':'/job/Dublin/Analyst_'+str(i)}
def payload(rows): return {'jobs':rows,'complete':True,'total':len(rows)}

class _FakeResp:
    def __init__(self, data): self._d = data
    def getcode(self): return 200
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self): return json.dumps(self._d).encode()

def fake_now(hour):
    class FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 6, hour, 37, tzinfo=timezone.utc)
    return FakeDatetime

def slot_hour(sid, want):
    slot = ingest._rotation_slot(sid)
    return (slot - want) % ingest.ROTATION_N  # hour where hour%N == slot, relative offset

class RotationTest(unittest.TestCase):
    def run_feed(self, d, sources, hour, payloads):
        def stub(req, timeout=None):
            url = req.full_url if hasattr(req, 'full_url') else req
            return _FakeResp(payloads[url])
        with patch.object(ingest, 'desc_enricher', None), \
             patch.object(ingest, 'datetime', fake_now(hour)), \
             patch.object(ingest.urllib.request, 'urlopen', stub):
            return ingest.ingest(sources, d)

    def hour_matching(self, sid, base=0):
        slot = ingest._rotation_slot(sid)
        return next(h for h in range(base, base + ingest.ROTATION_N) if h % ingest.ROTATION_N == slot)

    def hour_off(self, sid, base=0):
        slot = ingest._rotation_slot(sid)
        return next(h for h in range(base, base + ingest.ROTATION_N) if h % ingest.ROTATION_N != slot)

    def test_slot_partition_covers_all_slots(self):
        sources = json.loads(pathlib.Path('sources.json').read_text())
        wd = [s['ats'] + ':' + s['token'] for s in sources if s['ats'] == 'workday']
        self.assertGreaterEqual(len(wd), 20)
        slots = {ingest._rotation_slot(s) for s in wd}
        self.assertEqual(slots, set(range(ingest.ROTATION_N)))
        for s in wd:
            self.assertEqual(ingest._rotation_slot(s), ingest._rotation_slot(s))

    def test_rotated_source_skips_and_preserves_jobs(self):
        sid = 'workday:accenture'
        h_on = self.hour_matching(sid); h_off = self.hour_off(sid)
        with tempfile.TemporaryDirectory() as d:
            first = self.run_feed(d, [S], h_on, {S['url']: payload([job('1'), job('2')])})
            self.assertEqual(first['source_health'][0]['status'], 'OK_NONEMPTY')
            last_success = first['source_health'][0]['last_success_at']
            rot = self.run_feed(d, [S], h_off, {})
            r = rot['source_health'][0]
            self.assertEqual(r['status'], 'ROTATED')
            self.assertEqual(r['last_success_at'], last_success)
            self.assertNotIn(sid, rot['degraded_sources'])
            state = json.loads((pathlib.Path(d) / 'state.json').read_text())
            for k in (sid + ':1', sid + ':2'):
                self.assertTrue(state['jobs'][k]['active'])
                self.assertFalse(state['jobs'][k]['stale'])
            changes = json.loads((pathlib.Path(d) / 'last-changes.json').read_text())
            self.assertFalse(any(c['kind'] == 'REMOVED_FROM_FEED' for c in changes))
            again = self.run_feed(d, [S], self.hour_matching(sid, h_off + 1), {S['url']: payload([job('1'), job('2')])})
            self.assertEqual(again['source_health'][0]['status'], 'OK_NONEMPTY')

    def test_backoff_precedes_rotation(self):
        sid = 'workday:accenture'
        h_on = self.hour_matching(sid)
        with tempfile.TemporaryDirectory() as d:
            self.run_feed(d, [S], h_on, {S['url']: payload([job('1')])})
            state = json.loads((pathlib.Path(d) / 'state.json').read_text())
            state['sources'][sid]['next_attempt_at'] = '2999-01-01T00:00:00+00:00'
            (pathlib.Path(d) / 'state.json').write_text(json.dumps(state))
            h = self.run_feed(d, [S], h_on, {})
            self.assertEqual(h['source_health'][0]['status'], 'BACKOFF')

    def test_non_workday_source_not_rotated(self):
        gp = {'jobs': [{'shortcode': 'x1', 'title': 'Operations Analyst', 'url': 'https://apply.workable.com/workabletest/j/x1', 'city': 'Dublin', 'country': 'Ireland', 'published_on': '2026-12-06', 'description': 'operations analyst work'}]}
        sid = 'workable:workabletest'
        with tempfile.TemporaryDirectory() as d:
            h = self.run_feed(d, [G], self.hour_off('workday:' + sid.split(':')[1], 0), {G['url']: gp})
            self.assertIn(h['source_health'][0]['status'], ('OK_NONEMPTY', 'OK_ZERO', 'DEGRADED_PARTIAL'))
            self.assertNotEqual(h['source_health'][0]['status'], 'ROTATED')

    def test_429_backoff_still_applies_on_slot_hour(self):
        import urllib.error
        sid = 'workday:accenture'
        h_on = self.hour_matching(sid)
        def boom(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url if hasattr(req, 'full_url') else req, 429, 'Too Many Requests', {}, None)
        with tempfile.TemporaryDirectory() as d:
            with patch.object(ingest, 'desc_enricher', None), \
                 patch.object(ingest, 'datetime', fake_now(h_on)), \
                 patch.object(ingest.urllib.request, 'urlopen', boom):
                h = ingest.ingest([S], d)
            r = h['source_health'][0]
            self.assertEqual(r['status'], 'ERROR')
            self.assertEqual(r.get('http_status'), 429)
            state = json.loads((pathlib.Path(d) / 'state.json').read_text())
            self.assertIn('next_attempt_at', state['sources'][sid])

if __name__ == '__main__':
    unittest.main()
