import unittest
from datetime import date
import ranking

TODAY = date(2026, 12, 16)


class MonthAbbreviationTest(unittest.TestCase):
    def test_abbreviated_month_parses(self):
        # Pfizer's Workday text: 'Application Deadline: 16 Dec 2026'.
        iso, snippet = ranking.parse_deadline(
            '<b>Application Deadline: 16 Dec 2026 at 00:00 hours</b>', TODAY)
        self.assertEqual(iso, '2026-12-16')
        self.assertIn('16 Dec 2026', snippet)

    def test_full_month_still_parses(self):
        iso, _ = ranking.parse_deadline('Applications close 15 January 2027', TODAY)
        self.assertEqual(iso, '2027-01-15')

    def test_month_number_forms(self):
        self.assertEqual(ranking.parse_deadline('Apply by 2027-01-14', TODAY)[0], '2027-01-14')
        self.assertEqual(ranking.parse_deadline('Closing date: 14/01/2027', TODAY)[0], '2027-01-14')

    def test_no_cue_means_no_deadline(self):
        self.assertEqual(ranking.parse_deadline('16 Dec 2026 is our founding date', TODAY)[0], None)

    def test_past_date_is_not_a_deadline(self):
        self.assertEqual(ranking.parse_deadline('Application deadline 1 Dec 2026', TODAY)[0], None)


if __name__ == '__main__':
    unittest.main()
