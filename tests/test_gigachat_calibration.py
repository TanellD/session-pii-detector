"""Защита калибровки от test, пересечения выборок и изменения контракта."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import calibrate_gigachat_run as calibration


class CalibrationGuardsTests(unittest.TestCase):
    def invoke(self, mode, identity, selection=None, records=None):
        with tempfile.TemporaryDirectory(dir=ROOT / 'data') as folder:
            base = Path(folder)
            args = ['calibrate', mode, '--run', str(base / 'run'), '--selection', str(base / 'selection.json'),
                    '--output', str(base / 'result.json')]
            def read(path):
                return identity if path.name == 'identity.json' else selection
            with patch.object(sys, 'argv', args), patch.object(calibration, 'read', side_effect=read), \
                    patch.object(calibration, 'load', return_value=(dict(records=records or []), {}, [])), \
                    patch.object(calibration, 'search', side_effect=AssertionError('Search must not run')), \
                    patch.object(calibration, 'replay', side_effect=AssertionError('Replay must not run')):
                calibration.main()

    def test_fit_rejects_test_identity(self):
        with self.assertRaisesRegex(ValueError, 'validation only'):
            self.invoke('fit', dict(split='test'))

    def test_fit_rejects_test_record_under_validation_identity(self):
        with self.assertRaisesRegex(ValueError, 'validation only'):
            self.invoke('fit', dict(split='validation'), records=[dict(split='test')])

    def test_evaluate_rejects_validation(self):
        with self.assertRaisesRegex(ValueError, 'requires test'):
            self.invoke('evaluate', dict(split='validation'), selection={})

    def test_evaluate_rejects_overlapping_sessions(self):
        with self.assertRaisesRegex(ValueError, 'overlap'):
            self.invoke('evaluate', dict(split='test'), selection=dict(session_ids=['synthetic-overlap']),
                        records=[dict(session_id='synthetic-overlap')])

    def test_evaluate_rejects_different_contract(self):
        fields = dict(package_sha256='same', model='same', assignment_schema='array-v3',
                      prompt_sha256='same', runtime_sha256={}, context_messages=3)
        with self.assertRaisesRegex(ValueError, 'assignment_schema'):
            self.invoke('evaluate', dict(fields, split='test'),
                        selection=dict(session_ids=[], identity=dict(fields, assignment_schema='keyed-v2')))


if __name__ == '__main__':
    unittest.main()
