"""Check paired metrics on shared candidates while keeping failed sessions visible."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from report_linker_selection import Run, compare  # noqa: E402


def span(kind, start):
    return dict(type=kind, message_id='m1', start=start, end=start + 2, person_id='p1')


def record(sid):
    entities = [span('first_name', 0), span('email', 3), span('phone', 6)]
    return dict(session_id=sid, gold=dict(entities=entities), expected_first_alert=None,
                final_uncertain=False, people_count=1)


class LinkerSelectionReportTests(unittest.TestCase):
    def setUp(self):
        self.identity = dict(package_sha256='synthetic-sha', context_messages=3, split='test', mode='gold')
        self.records = {sid: record(sid) for sid in ('common', 'second')}
        self.predictions = {sid: dict(entities=row['gold']['entities'], first_alert=1)
                            for sid, row in self.records.items()}

    def test_common_quality_excludes_failure_and_class_slice_counts_pairs_touching_class(self):
        failure = dict(error_type='HTTPError', error='HTTP Error 503', message_index=1)
        reports = compare({
            'baseline': Run(self.identity, self.records, self.predictions, {}, {}, None),
            'candidate': Run(self.identity, self.records, {'common': self.predictions['common']},
                             {'second': failure}, {}, None),
        })
        self.assertEqual(reports['common_completed'], 1)
        self.assertEqual(reports['runs']['candidate']['coverage']['failure_kinds'], {'http': 1})
        self.assertEqual(reports['runs']['baseline']['coverage']['quality']['alerts']['session']['fp'], 2)
        common = reports['common']
        self.assertEqual(common['methods']['baseline']['quality']['alerts']['session']['fp'], 1)
        phone_pairs = common['slices']['gold_class']['phone']['candidate']['quality']['pairwise']['counts']
        self.assertEqual(phone_pairs['tp'], 2)

    def test_different_normalized_candidates_cannot_be_compared(self):
        different = {**self.predictions, 'common': dict(entities=[span('email', 3)], first_alert=None)}
        with self.assertRaisesRegex(ValueError, 'different normalized candidates'):
            compare({
                'baseline': Run(self.identity, self.records, self.predictions, {}, {}, None),
                'candidate': Run(self.identity, self.records, different, {}, {}, None),
            })


if __name__ == '__main__':
    unittest.main()
