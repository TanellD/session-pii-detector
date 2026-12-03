"""Проверки границ пакета и отказов до обращения к HF."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from prepare_hf_dataset import contained, digest, verify
import upload_hf_dataset


class ReleaseTests(unittest.TestCase):
    def test_paths_cannot_escape_package(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('../outside', 'train/../../outside', '/outside', 'C:/outside', '..\\outside'):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    contained(root, name)

    def test_tampered_and_unexpected_files_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            artifact = root / 'release-summary.json'
            artifact.write_text('{}', encoding='utf-8')
            (root / 'release-sha256.json').write_text(json.dumps({artifact.name: digest(artifact)}), encoding='utf-8')
            artifact.write_text('{"changed": true}', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'changed'):
                verify(root)
            (root / '.env').write_text('SYNTHETIC_TEST_ONLY=1', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'Unexpected'):
                verify(root)

    def test_dry_run_does_not_require_hf_or_token(self):
        with patch.object(sys, 'argv', ['upload_hf_dataset.py', '--release', 'unused', '--repo-id', 'demo/synthetic']), patch.object(upload_hf_dataset, 'verify', return_value={'status': 'verified'}), contextlib.redirect_stdout(io.StringIO()) as output:
            upload_hf_dataset.main()
        self.assertEqual(json.loads(output.getvalue())['action'], 'dry-run')

    def test_upload_rejects_missing_license_before_network(self):
        with patch.object(sys, 'argv', ['upload_hf_dataset.py', '--release', 'unused', '--repo-id', 'demo/synthetic', '--upload']), patch.object(upload_hf_dataset, 'verify', return_value={}), patch.object(upload_hf_dataset, 'read', return_value={'license': 'pending'}), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                upload_hf_dataset.main()


if __name__ == '__main__':
    unittest.main()
