import json
import pathlib
import tempfile
import unittest

import prescreen


def job(company='Acme', title='Operations Analyst', location='Dublin, Ireland',
        description='Operations analyst role.', url='https://x/jobs/1',
        state='IRELAND_LOCATION_MATCHED', deadline=None, status='OK', **extra):
    row = {'company': company, 'title': title, 'location': location,
           'description': description, 'job_url': url,
           'eligibility_review_state': state, 'irish_location_match':
               state == 'IRELAND_LOCATION_MATCHED', 'active': True,
           'source_status': status, 'ats': 'greenhouse',
           'first_seen_at': '2026-12-15T06:00:00+00:00',
           'last_changed_at': '2026-12-15T06:00:00+00:00',
           'application_deadline': deadline}
    row.update(extra)
    return row


class LaneTest(unittest.TestCase):
    def test_lane_words(self):
        self.assertEqual(prescreen.lane('Operations Analyst'), 'TIER1')
        self.assertEqual(prescreen.lane('Business Development Manager'), 'TIER2')
        self.assertIsNone(prescreen.lane('Senior Software Engineer'))
        self.assertIsNone(prescreen.lane('Barista'))

    def test_technical_and_professional_titles_are_vetoed(self):
        self.assertIsNone(prescreen.lane('Software Engineer, Differentiated Onboarding'))
        self.assertIsNone(prescreen.lane('Account Executive, SMB (DACH)'))
        self.assertIsNone(prescreen.lane('Sr. Legal Counsel, International Public Sector'))
        self.assertIsNone(prescreen.lane('Technical Recruiter'))
        self.assertIsNone(prescreen.lane('Recruiting Coordinator (12-Month Fixed Term Contract)'))
        self.assertIsNone(prescreen.lane('Talent Engagement Marketing Manager'))
        # Procurement sourcing is his lane and must survive the recruiting veto.
        self.assertEqual(prescreen.lane('Strategic Sourcer'), 'TIER1')
        self.assertEqual(prescreen.lane('Associate Sourcing Manager'), 'TIER1')
        self.assertEqual(prescreen.lane('Sales Strategy & Operations'), 'TIER1')

    def test_lab_and_manual_trades_are_vetoed(self):
        self.assertIsNone(prescreen.lane('QC Analyst'))
        self.assertIsNone(prescreen.lane('Micro Analyst'))
        self.assertIsNone(prescreen.lane('General Operative - Operations and Maintenance'))


class YearsTest(unittest.TestCase):
    def test_stated_requirement(self):
        self.assertEqual(prescreen.min_years('You will have a minimum of 5 years experience'), 5)
        self.assertEqual(prescreen.min_years('5+ years in supply chain'), 5)
        self.assertEqual(prescreen.min_years('3-6 years of experience required'), 3)

    def test_age_and_history_are_not_requirements(self):
        self.assertIsNone(prescreen.min_years('You must be 18 years of age or older'))
        self.assertIsNone(prescreen.min_years('No experience needed'))

    def test_no_text(self):
        self.assertIsNone(prescreen.min_years(''))


class SalaryTest(unittest.TestCase):
    def test_range_top(self):
        self.assertEqual(prescreen.salary_top('EUR 32,300-51,660'), 51660)
        self.assertEqual(prescreen.salary_top('€45,000'), 45000)
        self.assertEqual(prescreen.salary_top('€45k'), 45000)

    def test_missing(self):
        self.assertIsNone(prescreen.salary_top('Competitive salary'))
        self.assertIsNone(prescreen.salary_top('$90,000'))


class GateTest(unittest.TestCase):
    def screen(self, rows, applied=None, **kwargs):
        return prescreen.prescreen(rows, applied, dedupe_verified=applied is not None, **kwargs)

    def test_pass(self):
        result = self.screen([job()])
        self.assertEqual(result['counts']['PASSED'], 1)
        self.assertEqual(result['shortlist'][0]['company'], 'Acme')

    def test_location(self):
        result = self.screen([job(state='REMOTE_COUNTRY_REVIEW_PENDING',
                                  location='Remote, United States')])
        self.assertEqual(result['counts']['REMOTE_REVIEW'], 1)
        self.assertEqual(result['counts'].get('LOCATION_NOT_IRELAND', 0), 0)

    def test_non_irish_row_is_excluded_by_location(self):
        result = self.screen([job(location='London, United Kingdom',
                                  state='NON_IRISH', irish_location_match=False)])
        self.assertEqual(result['counts']['LOCATION_NOT_IRELAND'], 1)

    def test_title_not_lane(self):
        result = self.screen([job(title='Senior Software Engineer')])
        self.assertEqual(result['counts']['TITLE_NOT_LANE'], 1)

    def test_out_of_level(self):
        result = self.screen([job(title='Head of Operations')])
        self.assertEqual(result['counts']['TITLE_OUT_OF_LEVEL'], 1)

    def test_years_above_max(self):
        result = self.screen([job(description='You will have a minimum of 7 years experience')])
        self.assertEqual(result['counts']['YEARS_ABOVE_MAX'], 1)
        self.assertEqual(result['excluded'][0]['evidence'], '7 years stated')

    def test_salary_below_floor(self):
        result = self.screen([job(description='Salary EUR 28,000 per year')])
        self.assertEqual(result['counts']['SALARY_BELOW_FLOOR'], 1)

    def test_salary_straddling_floor_passes(self):
        result = self.screen([job(description='EUR 32,300-51,660')])
        self.assertEqual(result['counts']['PASSED'], 1)

    def test_work_rights(self):
        result = self.screen([job(description='Applicants must have unrestricted right to work in Ireland')])
        self.assertEqual(result['counts']['WORK_RIGHTS_RESTRICTED'], 1)

    def test_already_applied_by_url(self):
        applied = [{'company': 'Other', 'title': 'Other', 'url': 'https://x/jobs/1'}]
        result = self.screen([job()], applied=applied)
        self.assertEqual(result['counts']['ALREADY_APPLIED'], 1)

    def test_already_applied_by_company_and_title(self):
        applied = [{'company': 'ACME Ltd', 'title': 'Operations  Analyst'}]
        result = self.screen([job()], applied=applied)
        self.assertEqual(result['counts']['ALREADY_APPLIED'], 1)

    def test_agency_parenthetical_is_stripped(self):
        applied = [{'company': 'Abrivia (agency; client unnamed, well-known fleet management company)',
                    'title': 'Operations Analyst'}]
        result = self.screen([job(company='Abrivia')], applied=applied)
        self.assertEqual(result['counts']['ALREADY_APPLIED'], 1)

    def test_brand_parenthetical_is_stripped(self):
        applied = [{'company': 'Analog Devices (ADI)', 'title': 'Process and Operations'}]
        result = self.screen([job(company='Analog Devices', title='Process & Operations')],
                             applied=applied)
        # '&' against 'and' in the title still matches
        self.assertEqual(result['counts']['ALREADY_APPLIED'], 1)

    def test_same_company_different_role_is_allowed(self):
        applied = [{'company': 'Acme', 'title': 'Supply Chain Planner'}]
        result = self.screen([job()], applied=applied)
        self.assertEqual(result['counts']['PASSED'], 1)

    def test_missing_applied_list_is_flagged_not_silent(self):
        result = prescreen.prescreen([job()], None, dedupe_verified=False)
        self.assertFalse(result['dedupe_verified'])
        self.assertEqual(result['shortlist'][0]['dedupe_state'], 'APPLIED_LIST_MISSING')

    def test_tier_split_reported(self):
        result = self.screen([job(), job(title='Deal Pricing Manager', url='https://x/jobs/2')])
        self.assertEqual(result['counts']['PASSED_TIER1'], 1)
        self.assertEqual(result['counts']['PASSED_TIER2'], 1)

    def test_counts_reconcile(self):
        rows = [job(), job(title='Senior Software Engineer', url='https://x/jobs/2'),
                job(title='Head of Operations', url='https://x/jobs/3'),
                job(state='REMOTE_COUNTRY_REVIEW_PENDING', url='https://x/jobs/4'),
                job(description='EUR 20,000', url='https://x/jobs/5')]
        result = self.screen(rows)
        total = sum(v for k, v in result['counts'].items()
                    if k not in ('QUEUE', 'PASSED_TIER1', 'PASSED_TIER2'))
        self.assertEqual(total, result['counts']['QUEUE'])
        self.assertEqual(result['counts']['QUEUE'], len(rows))

    def test_uk_and_ireland_location_is_flagged(self):
        result = self.screen([job(location='UK & Ireland, United Kingdom, London')])
        self.assertIn('LOCATION_UK_IRELAND_AMBIGUOUS', result['shortlist'][0]['flags'])

    def test_failing_source_is_flagged_not_dropped(self):
        result = self.screen([job(status='ERROR')])
        self.assertEqual(result['counts']['PASSED'], 1)
        self.assertIn('SOURCE_ERROR', result['shortlist'][0]['flags'])

    def test_failing_source_with_fresh_data_is_not_called_stale(self):
        import datetime
        fresh = (datetime.datetime.now(datetime.timezone.utc)
                 - datetime.timedelta(hours=18)).isoformat()
        result = self.screen([job(status='ERROR', last_seen_at=fresh)])
        flags = result['shortlist'][0]['flags']
        self.assertIn('SOURCE_ERROR', flags)
        self.assertFalse(any(f.startswith('STALE_SOURCE') for f in flags))

    def test_failing_source_older_than_the_threshold_reads_as_stale(self):
        import datetime
        old = (datetime.datetime.now(datetime.timezone.utc)
               - datetime.timedelta(hours=30)).isoformat()
        result = self.screen([job(status='ERROR', last_seen_at=old)])
        flags = result['shortlist'][0]['flags']
        self.assertIn('STALE_SOURCE_30h', flags)
        self.assertNotIn('SOURCE_ERROR', flags)

    def test_fresh_row_carries_no_stale_flag(self):
        import datetime
        fresh = datetime.datetime.now(datetime.timezone.utc).isoformat()
        result = self.screen([job(last_seen_at=fresh)])
        self.assertFalse(any(f.startswith('STALE_SOURCE') for f in result['shortlist'][0]['flags']))
        self.assertLess(result['shortlist'][0]['source_age_hours'], 1)

    def test_stale_flag_carries_the_age(self):
        import datetime
        old = (datetime.datetime.now(datetime.timezone.utc)
               - datetime.timedelta(hours=30)).isoformat()
        result = self.screen([job(last_seen_at=old)])
        self.assertIn('STALE_SOURCE_30h', result['shortlist'][0]['flags'])

    def test_stale_flag_switches_to_days(self):
        import datetime
        old = (datetime.datetime.now(datetime.timezone.utc)
               - datetime.timedelta(hours=361)).isoformat()
        result = self.screen([job(last_seen_at=old)])
        self.assertIn('STALE_SOURCE_15d', result['shortlist'][0]['flags'])
        self.assertGreater(result['shortlist'][0]['source_age_hours'], 360)

    def test_stale_flag_helper(self):
        self.assertEqual(prescreen.stale_flag(None), 'STALE_SOURCE')
        self.assertEqual(prescreen.stale_flag(30), 'STALE_SOURCE_30h')
        self.assertEqual(prescreen.stale_flag(361), 'STALE_SOURCE_15d')

    def test_dated_before_undated_and_soonest_first(self):
        rows = [job(url='https://x/jobs/1'),
                job(url='https://x/jobs/2', deadline='2027-01-14'),
                job(url='https://x/jobs/3', deadline='2026-12-19')]
        result = self.screen(rows)
        self.assertEqual([r['job_url'] for r in result['shortlist']],
                         ['https://x/jobs/3', 'https://x/jobs/2', 'https://x/jobs/1'])


class HashedAppliedTest(unittest.TestCase):
    ROWS = [{'company': 'Analog Devices (ADI)', 'title': 'Process and Operations'},
            {'company': 'Abrivia (agency)', 'title': 'Operations Analyst'}]

    def test_hash_file_matches_like_raw_rows(self):
        import json as _json, tempfile, pathlib as _p
        with tempfile.TemporaryDirectory() as d:
            raw, hashed = _p.Path(d) / 'raw.json', _p.Path(d) / 'hashed.json'
            raw.write_text(_json.dumps(self.ROWS))
            prescreen.write_hashes(str(raw), str(hashed))
            result = prescreen.prescreen([job(company='Analog Devices',
                                              title='Process & Operations')],
                                         _json.loads(hashed.read_text()),
                                         dedupe_verified=True)
            self.assertEqual(result['counts']['ALREADY_APPLIED'], 1)
            text = hashed.read_text()
            self.assertNotIn('Analog', text)
            self.assertNotIn('Abrivia', text)
            self.assertNotIn('Operations', text)

    def test_hash_file_carries_no_personal_fields(self):
        hashes = prescreen.applied_hashes(self.ROWS)
        self.assertEqual(len(hashes), 2)
        self.assertTrue(all(len(h) == 64 for h in hashes))


class RunTest(unittest.TestCase):
    def test_run_writes_both_outputs(self):
        with tempfile.TemporaryDirectory() as d:
            queue = pathlib.Path(d) / 'queue.json'
            queue.write_text(json.dumps([job()]))
            applied = pathlib.Path(d) / 'applied.json'
            applied.write_text(json.dumps([]))
            out, md = pathlib.Path(d) / 'shortlist.json', pathlib.Path(d) / 'shortlist.md'
            prescreen.run(str(queue), str(applied), str(out), str(md))
            result = json.loads(out.read_text())
            self.assertEqual(result['counts']['PASSED'], 1)
            self.assertTrue(result['dedupe_verified'])
            self.assertIn('Acme', md.read_text())


if __name__ == '__main__':
    unittest.main()
