import unittest, datetime as dt
import liveness_dedup as L

class Classify(unittest.TestCase):
    def c(self, **k):
        d=dict(status=200,final_url='https://x.example/job/123',body='Operations Analyst. Apply now',apply_controls=True,expected_title='Operations Analyst',deadline=None,today=dt.date(2026,12,8))
        d.update(k); return L.classify_liveness(**d)
    def test_404_410_expired(self):
        self.assertEqual(self.c(status=404)[0],'expired'); self.assertEqual(self.c(status=410)[0],'expired')
    def test_throttle_and_server_errors_uncertain(self):
        for s in (401,403,429,451,500,502,503): self.assertEqual(self.c(status=s)[0],'uncertain',s)
    def test_bot_wall_uncertain_never_expired(self):
        self.assertEqual(self.c(body='Just a moment... Cloudflare Ray ID: abc',apply_controls=False)[0],'uncertain')
        self.assertEqual(self.c(body='Please complete the captcha',apply_controls=False)[0],'uncertain')
    def test_hard_banner_beats_apply_button(self):
        self.assertEqual(self.c(body='This job is no longer available',apply_controls=True)[0],'expired')
        self.assertEqual(self.c(body='This position has been filled',apply_controls=True)[0],'expired')
        self.assertEqual(self.c(body='This vacancy has expired')[0],'expired')
    def test_guards_against_false_hard_banners(self):
        self.assertEqual(self.c(body='Once the application form has been filled out, submit. Apply now')[0],'active')
        self.assertEqual(self.c(body='closed-loop systems engineer role. Apply now')[0],'active')
    def test_past_deadline_expired_future_ok(self):
        self.assertEqual(self.c(deadline=dt.date(2026,12,1))[0],'expired')
        self.assertEqual(self.c(deadline=dt.date(2026,12,20))[0],'active')
        self.assertEqual(self.c(deadline=dt.date(2026,12,8))[0],'active')
    def test_apply_control_active(self):
        self.assertEqual(self.c()[0],'active')
    def test_redirect_to_listing_expired_only_if_title_absent(self):
        self.assertEqual(self.c(final_url='https://x.example/careers',body='Browse 40 jobs. Apply filters',apply_controls=False)[0],'expired')
        self.assertEqual(self.c(final_url='https://x.example/careers',body='Operations Analyst role details',apply_controls=False,job_id_in_url=False)[0],'uncertain')
    def test_signin_redirect_uncertain(self):
        self.assertEqual(self.c(final_url='https://x.example/login?next=1',body='Sign in',apply_controls=False)[0],'uncertain')
    def test_little_text_or_no_apply_uncertain(self):
        self.assertEqual(self.c(body='hi',apply_controls=False)[0],'uncertain')
        self.assertEqual(self.c(body='Operations Analyst '*20,apply_controls=False)[0],'uncertain')
    def test_soft_pattern_needs_no_apply_control(self):
        self.assertEqual(self.c(body='Job expired '+'x '*60,apply_controls=False)[0],'expired')
        self.assertEqual(self.c(body='Job expired '+'x '*60,apply_controls=True)[0],'active')

class FeedMissing(unittest.TestCase):
    def test_expire_only_after_n_consecutive_misses(self):
        self.assertEqual(L.feed_status(missing_runs=1,n=3),'uncertain')
        self.assertEqual(L.feed_status(missing_runs=2,n=3),'uncertain')
        self.assertEqual(L.feed_status(missing_runs=3,n=3),'expired')
    def test_incomplete_feed_never_counts_a_miss(self):
        self.assertEqual(L.next_missing_runs(prev=2,present=False,feed_state='INCOMPLETE'),2)
        self.assertEqual(L.next_missing_runs(prev=2,present=False,feed_state='COMPLETE_EXPLICIT'),3)
        self.assertEqual(L.next_missing_runs(prev=2,present=True,feed_state='COMPLETE_EXPLICIT'),0)

class Keys(unittest.TestCase):
    def test_normalized_url_strips_tracking_and_case(self):
        a=L.normalize_url('HTTPS://Jobs.Example.com/job/123/?utm_source=x&gh_src=y&b=2#frag')
        b=L.normalize_url('https://jobs.example.com/job/123?b=2')
        self.assertEqual(a,b)
    def test_workday_req_key(self):
        self.assertEqual(L.workday_req_key('https://x.wd5.myworkdayjobs.com/en-US/Site/job/Dublin/Analyst_R-12345-1'),'R-12345')
        self.assertEqual(L.workday_req_key('https://x.wd5.myworkdayjobs.com/Site/job/Cork/Analyst_JR9988'),'JR9988')
        self.assertIsNone(L.workday_req_key('https://jobs.lever.co/x/abc'))
    def test_company_title_key(self):
        self.assertEqual(L.company_title_key('Acme Ltd.','Senior  Ops Analyst (Dublin) '),L.company_title_key('acme ltd','senior ops analyst (dublin)'))
    def test_simhash_near_dupes_and_distinct(self):
        t1=("We are hiring an operations analyst to own reporting across supply chain planning and customer delivery in Dublin. "
            "You will work with stakeholders every week to track service levels, investigate root causes of late orders and recommend process changes. "
            "The role suits someone with strong spreadsheet skills, clear written communication and an interest in continuous improvement. "
            "You will build dashboards, prepare monthly performance packs for the leadership team and support the planning cycle with accurate forecasts. "
            "Our team is friendly, hybrid and based close to the city centre with good transport links. We offer a competitive salary, pension, "
            "health cover, flexible hours and a learning budget. Previous experience in logistics, manufacturing or retail operations is an advantage "
            "but not essential, and training is provided for the right candidate who shows curiosity and ownership.")
        t2=t1.replace('friendly','welcoming')
        t3=("Experienced nurse manager needed for ward staffing rosters, clinical audit, patient safety reviews and mentoring junior nurses in a busy Galway hospital. "
            "You will lead a team of twenty, coordinate with consultants, manage incident reporting and ensure compliance with HIQA standards at all times. "
            "Registration with the Nursing and Midwifery Board is essential along with five years post registration experience and a management qualification. "
            "The post offers shift allowances, public sector pension, annual leave above statutory minimum and support for further study.")
        self.assertGreaterEqual(L.simhash_similarity(L.simhash(t1),L.simhash(t1)),1.0)
        self.assertGreaterEqual(L.simhash_similarity(L.simhash(t1),L.simhash(t2)),0.92)
        self.assertLess(L.simhash_similarity(L.simhash(t1),L.simhash(t3)),0.92)
    def test_simhash_short_text_is_none(self):
        self.assertIsNone(L.simhash('too short'))
    def test_dedup_groups_within_90_days_only(self):
        d=dt.date(2026,12,1)
        txt='We are hiring an operations analyst to own reporting across supply chain planning and customer delivery. '*4
        a={'key':'a','company':'A','title':'Ops Analyst','job_url':'https://a.example/1','description':txt,'seen':d}
        b={'key':'b','company':'A','title':'Ops Analyst II','job_url':'https://b.example/2','description':txt,'seen':d+dt.timedelta(days=30)}
        c={'key':'c','company':'A','title':'Ops Analyst III','job_url':'https://c.example/3','description':txt,'seen':d+dt.timedelta(days=200)}
        g=L.dedup([a,b,c])
        self.assertEqual(g['b'],'a'); self.assertNotIn('c',g)
    def test_dedup_by_url_and_company_title(self):
        a={'key':'a','company':'A','title':'Analyst','job_url':'https://a.example/1?utm_source=z','description':'','seen':dt.date(2026,12,1)}
        b={'key':'b','company':'B','title':'Other','job_url':'https://a.example/1','description':'','seen':dt.date(2026,12,2)}
        c={'key':'c','company':'a','title':'analyst','job_url':'https://c.example/9','description':'','seen':dt.date(2026,12,2)}
        g=L.dedup([a,b,c]); self.assertEqual(g['b'],'a'); self.assertEqual(g['c'],'a')

class AppliedHere(unittest.TestCase):
    applied=['Stripe','Atlas Copco Ireland Ltd','Version 1']
    def test_blocks_applied_company_variants(self):
        for name in ('Stripe','stripe, inc.','Atlas Copco','Version1','Version 1 Ltd'):
            self.assertTrue(L.applied_here(name,self.applied)['blocked'],name)
    def test_does_not_block_lookalikes(self):
        for name in ('Stripes Roofing','Copco Foods','Versioning Ltd','Atlas Travel'):
            self.assertFalse(L.applied_here(name,self.applied)['blocked'],name)
    def test_reports_matched_entry(self):
        self.assertEqual(L.applied_here('Stripe, Inc.',self.applied)['matched'],'Stripe')
    def test_empty_inputs(self):
        self.assertFalse(L.applied_here('',self.applied)['blocked']); self.assertFalse(L.applied_here('Stripe',[])['blocked'])
if __name__=='__main__': unittest.main()
