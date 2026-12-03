"""Перенос LF/CRLF не меняет происхождение политик; подмена весов отвергается."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'deliverables/03-mvp-2026-12-04-v5/sources.json'
SCRIPT=ROOT/'tools/export_mvp_risk_policies.py'


class MVPRiskExportTests(unittest.TestCase):
    def test_lf_and_crlf_sources_produce_same_verifiable_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); source=root/'sources.json'; output=root/'configs'
            content=SOURCE.read_bytes().replace(b'\r\n',b'\n')
            source.write_bytes(content)
            command=[sys.executable,str(SCRIPT),'--source',str(source),'--output',str(output)]
            subprocess.run(command,check=True,capture_output=True)
            manifest=(output/'mvp-risk-provenance.json').read_bytes()
            source.write_bytes(content.replace(b'\n',b'\r\n'))
            for policy in output.glob('runtime-risk-*.json'):
                policy.write_bytes(policy.read_bytes().replace(b'\n',b'\r\n'))
            subprocess.run(command+['--check'],check=True,capture_output=True)
            self.assertEqual((output/'mvp-risk-provenance.json').read_bytes(),manifest)

    def test_changed_weight_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            command=[sys.executable,str(SCRIPT),'--output',str(root)]
            subprocess.run(command,check=True,capture_output=True)
            path=root/'runtime-risk-gemma-validation-joint.json'
            policy=json.loads(path.read_text(encoding='utf-8'))
            policy['weights']['email']=0.01
            path.write_text(json.dumps(policy),encoding='utf-8')
            result=subprocess.run(command+['--check'],capture_output=True)
            self.assertNotEqual(result.returncode,0)


if __name__=='__main__': unittest.main()
