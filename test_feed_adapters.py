"""Offline tests for feed_adapters.py. Fixtures are trimmed copies of live provider
payloads captured on 20 Dec 2026, so the parsers are tested against real shapes
without touching the network."""
import json
import re
import sys
import types
import unittest

# stub the collector's ingest module so the parsers can be tested offline
ingest = types.ModuleType("ingest")
IRISH = re.compile(r"ireland|dublin|cork|galway|limerick|kildare|wicklow|swords|waterford|athlone|dundalk|meath|louth", re.I)
ingest.irish_location = lambda loc: bool(IRISH.search(loc or ""))
ingest.remote_ireland_pending = lambda loc, irish: (not irish) and bool(re.search(r"remote", loc or "", re.I))
ingest.LANES = re.compile(r"operations|project|analyst|coordinator|supply|logistics|planning|programme|program", re.I)
sys.modules.setdefault("ingest", ingest)

import feed_adapters as FA  # noqa: E402

BAMBOO = {"meta": {"totalCount": 3}, "result": [
    {"id": "298", "jobOpeningName": "Monitoring Surveyor", "departmentLabel": "Surveying",
     "employmentStatusLabel": "Permanent", "location": {"city": "Dublin", "state": None},
     "atsLocation": {"country": None, "city": "Dublin"}, "isRemote": None},
    {"id": "281", "jobOpeningName": "General Applications", "employmentStatusLabel": "Permanent",
     "location": {"city": ".", "state": None}, "atsLocation": {"country": None, "city": None}},
    {"id": "305", "jobOpeningName": "Site Engineer", "employmentStatusLabel": "Contract",
     "location": {"city": "Cork", "state": None}, "atsLocation": {"country": None}, "isRemote": True},
]}

PERSONIO = """<workzag-jobs>
  <position>
    <id>2884589</id>
    <name>Brand Ambassador - Dublin</name>
    <office>County Dublin</office>
    <department>Client Services</department>
    <employmentType>part-time</employmentType>
    <createdAt>2026-12-01T09:00:00+00:00</createdAt>
    <jobDescriptions><jobDescription><name>Mission</name>
      <value><![CDATA[<p>Join our team in Dublin</p>]]></value></jobDescription></jobDescriptions>
  </position>
  <position>
    <id>2884590</id>
    <name>Warehouse Operative</name>
    <office>Cork</office>
    <department>Operations</department>
  </position>
</workzag-jobs>"""

WORKABLE = {"name": "Davy", "jobs": [
    {"shortcode": "A93F1C1EFD", "title": "Business Analyst", "city": "Dublin",
     "state": "County Dublin", "country": "Ireland", "url": "https://apply.workable.com/j/A93F1C1EFD",
     "published_on": "2026-12-19", "description": "<p>Reporting and performance analysis</p>"},
    {"shortcode": "B11F2D2FGE", "title": "Client Services Administrator", "city": "Cork",
     "state": "County Cork", "country": "Ireland", "url": None, "published_on": "2026-12-18"},
]}


class BambooHR(unittest.TestCase):
    SRC = {"ats": "bamboohr", "token": "murphygs", "company": "Murphy GS",
           "url": "https://murphygs.bamboohr.com/careers"}

    def test_every_row_parsed(self):
        self.assertEqual(len(FA.normalize_bamboohr(self.SRC, BAMBOO)), 3)

    def test_dot_city_is_blanked_not_guessed(self):
        recs = FA.normalize_bamboohr(self.SRC, BAMBOO)
        general = [r for r in recs if r["title"] == "General Applications"][0]
        self.assertEqual(general["location"], "")

    def test_irish_row_flagged_and_url_built(self):
        recs = FA.normalize_bamboohr(self.SRC, BAMBOO)
        dublin = [r for r in recs if r["title"] == "Monitoring Surveyor"][0]
        self.assertTrue(dublin["irish_location_match"])
        self.assertEqual(dublin["job_url"], "https://murphygs.bamboohr.com/careers/298")

    def test_remote_flag_appended(self):
        recs = FA.normalize_bamboohr(self.SRC, BAMBOO)
        remote = [r for r in recs if r["title"] == "Site Engineer"][0]
        self.assertIn("Remote", remote["location"])

    def test_schema_drift_raises(self):
        with self.assertRaises(ValueError):
            FA.normalize_bamboohr(self.SRC, {"result": None})


class Personio(unittest.TestCase):
    SRC = {"ats": "personio", "token": "fmi", "company": "FMI", "url": "https://fmi.jobs.personio.com"}

    def test_positions_parsed(self):
        recs = FA.normalize_personio(self.SRC, PERSONIO)
        self.assertEqual(len(recs), 2)
        self.assertEqual(recs[0]["title"], "Brand Ambassador - Dublin")
        self.assertTrue(recs[0]["job_url"].endswith("/job/2884589"))
        self.assertIn("Join our team", recs[0]["description"])
        self.assertTrue(recs[0]["irish_location_match"])

    def test_truncated_feed_keeps_complete_positions(self):
        truncated = PERSONIO[: PERSONIO.index("</position>") + 11] + "\n  <position><id>2884"
        self.assertEqual(len(FA.normalize_personio(self.SRC, truncated)), 1)

    def test_html_page_raises(self):
        with self.assertRaises(ValueError):
            FA.normalize_personio(self.SRC, "<html>blocked</html>")


class Workable(unittest.TestCase):
    SRC = {"ats": "workable", "token": "davy", "company": "Davy",
           "url": "https://apply.workable.com/davy/"}

    def test_jobs_parsed(self):
        self.assertEqual(len(FA.normalize_workable_widget(self.SRC, WORKABLE)), 2)

    def test_country_present_without_scraping(self):
        recs = FA.normalize_workable_widget(self.SRC, WORKABLE)
        ba = [r for r in recs if r["title"] == "Business Analyst"][0]
        self.assertEqual(ba["location"], "Dublin, County Dublin, Ireland")
        self.assertTrue(ba["irish_location_match"])
        self.assertEqual(ba["job_url"], "https://apply.workable.com/j/A93F1C1EFD")

    def test_missing_url_falls_back_to_slug_path(self):
        recs = FA.normalize_workable_widget(self.SRC, WORKABLE)
        other = [r for r in recs if r["title"] == "Client Services Administrator"][0]
        self.assertEqual(other["job_url"], "https://apply.workable.com/davy/j/B11F2D2FGE/")

    def test_schema_drift_raises(self):
        with self.assertRaises(ValueError):
            FA.normalize_workable_widget(self.SRC, {"jobs": "nope"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
