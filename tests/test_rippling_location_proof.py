import unittest, copy
from ats_extra import full_list_pagination

SRC = {'ats': 'rippling'}

def row(uuid, label, name='Analyst', dept='Ops'):
    return {'uuid': uuid, 'name': name, 'department': dept,
            'url': f'https://ats.rippling.com/test/jobs/{uuid}',
            'workLocation': {'label': label, 'id': label}}

class RipplingLocationProof(unittest.TestCase):
    def test_distinct_labels_identical_payload_completes(self):
        rows = [row('a', 'Dublin, Ireland'), row('a', 'Dublin - Hybrid'), row('b', 'Cork')]
        state, proof = full_list_pagination(rows, SRC)
        self.assertEqual(state, 'COMPLETE_EXPLICIT')
        self.assertTrue(proof['multilocation_merge'])
        self.assertEqual(proof['rows'], 3)
        self.assertEqual(proof['distinct_stable_ids'], 2)

    def test_conflicting_payload_fails_closed(self):
        rows = [row('a', 'Dublin, Ireland', name='Analyst'),
                row('a', 'Cork', name='Senior Analyst')]
        state, _ = full_list_pagination(rows, SRC)
        self.assertEqual(state, 'INCOMPLETE')

    def test_repeated_location_label_is_accepted(self):
        # Live Rippling board, 16 Dec 2026: one uuid listed 'New York, NY'
        # twice in a 20-row group. A repeated label is redundant, not
        # contradictory, and it was parking the whole source as INCOMPLETE.
        rows = [row('a', 'Dublin, Ireland'), row('a', 'Dublin, Ireland'), row('b', 'Cork')]
        state, proof = full_list_pagination(rows, SRC)
        self.assertEqual(state, 'COMPLETE_EXPLICIT')
        self.assertTrue(proof['multilocation_merge'])

    def test_missing_id_fails_closed(self):
        rows = [row('a', 'Dublin, Ireland'), {'name': 'Analyst',
                'workLocation': {'label': 'Cork', 'id': 'Cork'}}]
        state, _ = full_list_pagination(rows, SRC)
        self.assertEqual(state, 'INCOMPLETE')

    def test_empty_label_fails_closed(self):
        rows = [row('a', 'Dublin, Ireland'), row('a', '  ')]
        state, _ = full_list_pagination(rows, SRC)
        self.assertEqual(state, 'INCOMPLETE')

    def test_non_dict_worklocation_fails_closed(self):
        rows = [row('a', 'Dublin, Ireland'),
                {'uuid': 'a', 'name': 'Analyst', 'department': 'Ops',
                 'url': 'https://ats.rippling.com/test/jobs/a',
                 'workLocation': 'Cork'}]
        state, _ = full_list_pagination(rows, SRC)
        self.assertEqual(state, 'INCOMPLETE')

    def test_other_providers_stay_fail_closed(self):
        rows = [{'id': 'a', 'text': 'x'}, {'id': 'a', 'text': 'x'}]
        state, _ = full_list_pagination(rows, {'ats': 'lever'})
        self.assertEqual(state, 'INCOMPLETE')

if __name__ == '__main__':
    unittest.main()
