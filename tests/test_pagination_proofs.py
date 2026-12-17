import json,pathlib,tempfile,unittest
import ingest,ats_extra
from ats_extra import full_list_pagination, pagination_proof

def ashby_payload(n):
    return {'jobs':[{'id':'id-%d'%i,'title':'Analyst %d'%i,'jobUrl':'https://jobs.ashbyhq.com/x/%d'%i,'location':'Dublin','descriptionPlain':'ops analyst'} for i in range(n)],'apiVersion':1}
def lever_payload(n):
    return [{'id':'id-%d'%i,'text':'Analyst %d'%i,'hostedUrl':'https://jobs.lever.co/x/%d'%i,'categories':{'location':'Dublin'},'lists':[]} for i in range(n)]
def workable_payload(n):
    return {'name':'Crown','jobs':[{'shortcode':'SC%d'%i,'title':'Analyst %d'%i,'url':'https://apply.workable.com/x/j/%d'%i,'country':'IE'} for i in range(n)]}

class FullListProofTest(unittest.TestCase):
    def test_ashby_complete_with_proof(self):
        state,proof=full_list_pagination(ashby_payload(12),{'ats':'ashby'})
        self.assertEqual(state,'COMPLETE_EXPLICIT')
        self.assertEqual(proof['method'],'PROVIDER_FULL_LIST_CONTRACT')
        self.assertEqual(proof['rows'],12);self.assertEqual(proof['distinct_stable_ids'],12)
        self.assertFalse(proof['continuation_fields_present'])
    def test_lever_and_workable_complete(self):
        self.assertEqual(full_list_pagination(lever_payload(22),{'ats':'lever'})[0],'COMPLETE_EXPLICIT')
        self.assertEqual(full_list_pagination(workable_payload(23),{'ats':'workable'})[0],'COMPLETE_EXPLICIT')
    def test_empty_list_is_genuine_zero(self):
        self.assertEqual(full_list_pagination([],{'ats':'gem'})[0],'COMPLETE_EXPLICIT')
        self.assertEqual(full_list_pagination([],{'ats':'rippling'})[0],'COMPLETE_EXPLICIT')
    def test_continuation_metadata_fails_closed(self):
        p=ashby_payload(3);p['hasMore']=True
        self.assertEqual(full_list_pagination(p,{'ats':'ashby'})[0],'INCOMPLETE')
        p=ashby_payload(3);p['nextCursor']='abc'
        self.assertEqual(full_list_pagination(p,{'ats':'ashby'})[0],'INCOMPLETE')
    def test_duplicate_ids_not_complete(self):
        p=ashby_payload(3);p['jobs'][1]['id']=p['jobs'][0]['id']
        self.assertEqual(full_list_pagination(p,{'ats':'ashby'})[0],'INCOMPLETE')
    def test_missing_id_not_complete(self):
        p=lever_payload(3);del p[1]['id']
        self.assertEqual(full_list_pagination(p,{'ats':'lever'})[0],'INCOMPLETE')
    def test_unexpected_envelope_not_verified(self):
        self.assertEqual(full_list_pagination({'unexpected':1},{'ats':'ashby'})[0],'NOT_VERIFIED')
        self.assertEqual(full_list_pagination({'jobs':'notalist'},{'ats':'workable'})[0],'NOT_VERIFIED')
        self.assertEqual(full_list_pagination({'jobs':[]},{'ats':'lever'})[0],'NOT_VERIFIED')
    def test_other_providers_untouched(self):
        self.assertEqual(full_list_pagination({'jobs':[]},{'ats':'greenhouse'}),(None,None))
    def test_evidence_and_receipt_integration(self):
        S={'ats':'ashby','token':'t','company':'T','url':'https://api.ashbyhq.com/posting-api/job-board/t'}
        p=ashby_payload(4)
        for j in p['jobs']: j.update(publishedAt='2026-01-01T00:00:00Z')
        with unittest.mock.patch.object(ingest,'desc_enricher',None):
            with tempfile.TemporaryDirectory() as d:
                h=ingest.ingest([S],d,fetcher=lambda _:p)
        r=h['source_health'][0]
        self.assertEqual(r['pagination_state'],'COMPLETE_EXPLICIT')
        self.assertEqual(r['pagination_proof']['rows'],4)
        self.assertNotIn('ashby:t',h['pagination_unverified_sources'])
    def test_proof_none_when_not_complete(self):
        self.assertIsNone(pagination_proof([],{'ats':'gem'},'INCOMPLETE'))
        self.assertIsNone(pagination_proof({}, {'ats':'greenhouse'},'COMPLETE_EXPLICIT'))

CROWN={'ats':'workable','token':'crown-global','company':'Crown Global',
       'url':'https://apply.workable.com/api/v1/widget/accounts/crown-global'}

def crown_payload():
    # Live shape on 17 Dec 2026: one row per (job, country) under one shortcode.
    return {'name':'Crown','jobs':[
        {'shortcode':'SC1','title':'Estimator','url':'https://apply.workable.com/j/SC1',
         'country':'Ireland','city':'','state':'','locations':[{'country':'Ireland'}]},
        {'shortcode':'SC1','title':'Estimator','url':'https://apply.workable.com/j/SC1',
         'country':'United Kingdom','city':'','state':'','locations':[{'country':'United Kingdom'}]},
        {'shortcode':'SC2','title':'Foreman','url':'https://apply.workable.com/j/SC2',
         'country':'Ireland','city':'','state':'','locations':[{'country':'Ireland'}]},
    ]}

class WorkableMultilocationTest(unittest.TestCase):
    def test_repeats_that_only_differ_by_location_are_complete(self):
        state,proof=full_list_pagination(crown_payload(),CROWN)
        self.assertEqual(state,'COMPLETE_EXPLICIT')
        self.assertTrue(proof['multilocation_merge'])
        self.assertEqual(proof['rows'],3);self.assertEqual(proof['distinct_stable_ids'],2)

    def test_repeats_that_differ_beyond_location_fail_closed(self):
        p=crown_payload();p['jobs'][1]['title']='Something else'
        self.assertEqual(full_list_pagination(p,CROWN)[0],'INCOMPLETE')

    def test_a_replayed_page_fails_closed(self):
        # Every row duplicated is a pagination loop, not a location listing.
        p={'name':'Crown','jobs':[]}
        for i in range(4):
            row={'shortcode':'SC%d'%i,'title':'Role %d'%i,'url':'https://apply.workable.com/j/SC%d'%i,'country':'Ireland'}
            p['jobs']+= [row,dict(row)]
        self.assertEqual(full_list_pagination(p,CROWN)[0],'INCOMPLETE')

    def test_repeat_group_without_a_country_fails_closed(self):
        p=crown_payload();del p['jobs'][0]['country'];del p['jobs'][1]['country']
        self.assertEqual(full_list_pagination(p,CROWN)[0],'INCOMPLETE')

    def test_merged_rows_keep_the_irish_location(self):
        with unittest.mock.patch.object(ingest,'desc_enricher',None):
            with tempfile.TemporaryDirectory() as d:
                ingest.ingest([CROWN],d,fetcher=lambda _:crown_payload())
                state=json.loads((pathlib.Path(d)/'state.json').read_text())
        rec=[r for r in state['jobs'].values() if r['id']=='SC1'][0]
        self.assertTrue(rec['irish_location_match'])
        self.assertIn('Ireland',rec['location'])

class PaginationReasonTest(unittest.TestCase):
    def test_reason_names_the_duplicate_ids(self):
        p={'name':'Crown','jobs':[{'shortcode':'A','title':'x','url':'https://x/1'},
                                 {'shortcode':'A','title':'y','url':'https://x/2'}]}
        self.assertIn('distinct ids',ats_extra.pagination_reason(p,CROWN))

    def test_reason_is_empty_when_complete(self):
        self.assertEqual(ats_extra.pagination_reason(workable_payload(3),{'ats':'workable'}),'')

    def test_failed_poll_reports_the_real_reason(self):
        p={'name':'Crown','jobs':[{'shortcode':'A','title':'Operations Analyst','url':'https://x/1'},
                                 {'shortcode':'A','title':'Operations Manager','url':'https://x/2'}]}
        with unittest.mock.patch.object(ingest,'desc_enricher',None):
            with tempfile.TemporaryDirectory() as d:
                h=ingest.ingest([CROWN],d,fetcher=lambda _:p)
        r=h['source_health'][0]
        self.assertEqual(r['pagination_state'],'INCOMPLETE')
        self.assertIn('distinct ids',r['pagination_reason'])
        self.assertIn('distinct ids',r['failure_reason'])
        self.assertNotIn('further page',r['failure_reason'])

import unittest.mock
if __name__=='__main__': unittest.main()
