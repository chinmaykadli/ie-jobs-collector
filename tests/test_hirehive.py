import json,unittest
import ingest,ats_extra,hirehive

SRC={'ats':'hirehive','company':'Acme IE','token':'acme','url':'https://acme.hirehive.com/api/v2/jobs?page_size=100','owning_board':'https://acme.hirehive.com'}
def job(i,cc='IE',loc='Dublin'):
    return {'id':'job_%d'%i,'title':'Operations Analyst %d'%i,'location':loc,'country':{'name':{'IE':'Ireland','US':'United States'}[cc],'code':cc},
            'published_date':'2026-12-01T09:00:00Z','hosted_url':'https://acme.hirehive.com/jobs/job_%d'%i,
            'description':{'html':'<p>Run <b>operations</b> reporting</p>'}}
def page(items,n=1,total=None,pages=1,nxt=False):
    return {'meta':{'page_size':100,'page':n,'total_items':len(items) if total is None else total,'total_pages':pages,'has_next_page':nxt},'items':items}

class FakeFetch:
    def __init__(self,pages): self.pages=pages; self.calls=[]
    def __call__(self,url):
        self.calls.append(url); return self.pages[len(self.calls)-1]

class HireHiveTest(unittest.TestCase):
    def test_pull_walks_all_pages_and_aggregates(self):
        f=FakeFetch([page([job(1),job(2)],1,total=3,pages=2,nxt=True),page([job(3)],2,total=3,pages=2)])
        res=hirehive.pull(SRC['url'],fetch=f)
        self.assertEqual([j['id'] for j in res['items']],['job_1','job_2','job_3'])
        self.assertFalse(res['meta']['has_next_page']); self.assertEqual(res['meta']['total_items'],3)
        self.assertEqual(len(f.calls),2); self.assertIn('page=2',f.calls[1]); self.assertIn('page_size=100',f.calls[1])
    def test_failed_page_fails_whole_board(self):
        def f(url):
            if 'page=2' in url: raise IOError('boom')
            return page([job(1)],1,total=2,pages=2,nxt=True)
        with self.assertRaises(IOError): hirehive.pull(SRC['url'],fetch=f)
    def test_pull_stops_runaway_pagination(self):
        f=lambda url: page([job(1)],1,total=9999,pages=9999,nxt=True)
        with self.assertRaises(ValueError): hirehive.pull(SRC['url'],fetch=f,max_pages=5)
    def test_pagination_complete_only_when_counts_match(self):
        self.assertEqual(ats_extra.pagination_evidence(page([job(1),job(2)]),SRC),'COMPLETE_EXPLICIT')
        self.assertEqual(ats_extra.pagination_evidence(page([job(1)],total=2),SRC),'INCOMPLETE')
        self.assertEqual(ats_extra.pagination_evidence(page([job(1)],nxt=True),SRC),'INCOMPLETE')
        dup=page([job(1),job(1)]); self.assertEqual(ats_extra.pagination_evidence(dup,SRC),'INCOMPLETE')
        self.assertEqual(ats_extra.pagination_evidence({'items':[]},SRC),'NOT_VERIFIED')
        self.assertEqual(ats_extra.pagination_evidence(page([]),SRC),'COMPLETE_EXPLICIT')
    def test_normalize_irish_job(self):
        out=ats_extra.normalize(SRC,page([job(1)]))
        self.assertEqual(len(out),1); j=out[0]
        self.assertEqual(j['key'],'hirehive:acme:job_1'); self.assertEqual(j['ats'],'hirehive')
        self.assertTrue(j['irish_location_match']); self.assertEqual(j['job_url'],'https://acme.hirehive.com/jobs/job_1')
        self.assertEqual(j['description_state'],'PRESENT'); self.assertNotIn('<p>',j['description'])
        self.assertEqual(j['timestamp_semantics'],'published_date'); self.assertEqual(j['source_posted_at'],'2026-12-01T09:00:00Z')
        self.assertTrue(j['context_candidate'])
    def test_non_irish_job_not_matched(self):
        j=ats_extra.normalize(SRC,page([job(1,cc='US',loc='Austin, TX')]))[0]
        self.assertFalse(j['irish_location_match'])
    def test_country_code_ie_counts_even_with_bare_city(self):
        j=ats_extra.normalize(SRC,page([job(1,cc='IE',loc='Limerick')]))[0]
        self.assertTrue(j['irish_location_match'])
    def test_missing_title_or_url_or_id_fails_closed(self):
        for k in ('title','hosted_url','id'):
            p=page([job(1)]); del p['items'][0][k]
            with self.assertRaises(ValueError): ats_extra.normalize(SRC,p)
    def test_non_https_url_rejected(self):
        p=page([job(1)]); p['items'][0]['hosted_url']='http://x'
        with self.assertRaises(ValueError): ats_extra.normalize(SRC,p)
    def test_schema_drift(self):
        with self.assertRaises(ValueError): ats_extra.normalize(SRC,{'jobs':[]})
    def test_host_must_be_hirehive(self):
        self.assertTrue(hirehive.valid_url('https://acme.hirehive.com/api/v2/jobs?page_size=100'))
        self.assertFalse(hirehive.valid_url('https://evil.example/api/v2/jobs'))
        self.assertFalse(hirehive.valid_url('http://acme.hirehive.com/api/v2/jobs'))
        self.assertFalse(hirehive.valid_url('https://hirehive.com.evil.example/api/v2/jobs'))
if __name__=='__main__': unittest.main()
