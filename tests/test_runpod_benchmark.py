"""Offline integration: endpoint contract, dry run, own history and resume identity."""

# ruff: noqa: E402
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import run_linker_benchmark as runner


class RunpodBenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'data')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.package = self.base / 'package'
        doc = dict(session_id='synthetic-probe', messages=[dict(id='m1', text='Макетимир'),
                   dict(id='m2', text='Пробов')], entities=[
                       dict(message_id='m1', type='first_name', start=0, end=9, person_id='gold-marker'),
                       dict(message_id='m2', type='last_name', start=0, end=6, person_id='gold-marker')])
        row = dict(session_id=doc['session_id'], gold=doc, expected_first_alert=None, final_uncertain=False)
        files = {
            'validation/targets/snapshot.json': json.dumps(dict(records=[row])),
            'validation/inputs/sessions.json': json.dumps([dict(session_id=doc['session_id'], messages=doc['messages'])]),
            'validation/inputs/ner.jsonl': json.dumps(runner.gold_input(doc)) + '\n',
            'baseline-policy.json': (ROOT / 'configs/runtime-risk-policy.json').read_text(encoding='utf-8'),
        }
        for name, content in files.items():
            path = self.package / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
        runner.write(self.package / 'manifest.json', dict(synthetic_only=True, files={
            name: hashlib.sha256((self.package / name).read_bytes()).hexdigest() for name in files}))
        self.config = self.base / 'config.json'
        runner.write(self.config, dict(version='test', model='synthetic-model',
            base_url='http://127.0.0.1:18000/v1', api_key_env='SYNTHETIC_RUNPOD_TEST_KEY',
            context_messages=3, max_tokens=4096))
        self.run = self.base / 'run'

    def invoke(self, *extra):
        args = ['runner', '--package', str(self.package), '--api-config', str(self.config),
                '--deployment-id', 'synthetic-revision-bf16', '--run', str(self.run), *extra]
        with patch.object(sys, 'argv', args), contextlib.redirect_stdout(io.StringIO()) as output:
            runner.main()
        return output.getvalue()

    def test_dry_run_needs_no_key_or_endpoint_and_writes_no_run(self):
        with patch.dict(os.environ, {'SYNTHETIC_RUNPOD_TEST_KEY': ''}), patch.object(
            runner, 'ChatCompletion', side_effect=AssertionError('Network must not be constructed')):
            plan = json.loads(self.invoke('--limit', '1', '--dry-run'))
        self.assertFalse(plan['api_called'])
        self.assertEqual(plan['sessions'], 1)
        self.assertFalse(self.run.exists())

    def test_gold_mode_works_without_a_ner_export(self):
        manifest_path = self.package / 'manifest.json'
        manifest = runner.read(manifest_path)
        ner = 'validation/inputs/ner.jsonl'
        del manifest['files'][ner]
        (self.package / ner).unlink()
        runner.write(manifest_path, manifest)
        with patch.object(runner, 'ChatCompletion', side_effect=AssertionError('Network must not be constructed')):
            self.assertEqual(json.loads(self.invoke('--mode', 'gold', '--dry-run'))['sessions'], 1)
            with self.assertRaisesRegex(ValueError, 'manifest-pinned file'):
                self.invoke('--mode', 'real-ner', '--dry-run')

    def test_local_weights_are_part_of_resume_identity(self):
        weights = self.base / 'weights.json'
        model = dict(version='context-nb-v1', counts={'1': 2}, tokens={'1': {'type=first_name': 2}})
        runner.write(weights, model)
        args = ['runner', '--package', str(self.package), '--run', str(self.run),
                '--linker', 'context_nb_linker:load', '--linker-weights', str(weights),
                '--no-local-cache', '--mode', 'gold']
        with patch.object(sys, 'argv', args), contextlib.redirect_stdout(io.StringIO()):
            runner.main()
        metrics = runner.read(self.run / 'baseline-metrics.json')
        self.assertEqual(metrics['linker']['counts']['tp'], 1)
        self.assertEqual(metrics['timing']['fresh_calls'], 2)
        self.assertFalse((self.run / 'request-cache').exists())
        model['counts']['1'] = 3
        runner.write(weights, model)
        with patch.object(sys, 'argv', [*args, '--resume']):
            with self.assertRaisesRegex(ValueError, 'unchanged identity'):
                runner.main()

    def test_api_path_uses_contract_own_history_and_guards_resume(self):
        sent = []

        def completion(body):
            request = json.loads(body['messages'][-1]['content'])
            sent.append(request)
            self.assertEqual(body['model'], 'synthetic-model')
            self.assertEqual(body['response_format']['type'], 'json_schema')
            self.assertNotIn('gold-marker', json.dumps(body))
            people = request['known_people']
            owner = people[0]['person_id'] if people else 'new:1'
            assignments = [dict(candidate_id=c['candidate_id'], owners=[owner], service_contact=False)
                           for c in request['candidates']]
            return dict(choices=[dict(finish_reason='stop', message=dict(
                content=json.dumps(dict(assignments=assignments))))])

        with patch.dict(os.environ, {'SYNTHETIC_RUNPOD_TEST_KEY': 'synthetic-key'}), patch.object(
            runner, 'ChatCompletion', return_value=completion):
            self.invoke()
            self.invoke('--resume')
            with self.assertRaisesRegex(ValueError, 'unchanged identity'):
                self.invoke('--resume', '--deployment-id', 'changed-backend')
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0]['known_people'], [])
        self.assertTrue(sent[1]['known_people'])
        report = runner.read(self.run / 'baseline-metrics.json')
        self.assertEqual((report['total'], report['completed'], report['failed']), (1, 1, 0))
        self.assertNotIn('synthetic-key', (self.run / 'identity.json').read_text())

    def test_env_file_loads_only_selected_secret(self):
        env_file = self.base / 'synthetic.env'
        env_file.write_text('SYNTHETIC_RUNPOD_TEST_KEY="synthetic-key"\nUNRELATED_SYNTHETIC_KEY=unused\n')
        with patch.dict(os.environ, {'SYNTHETIC_RUNPOD_TEST_KEY': ''}):
            settings = runner.api_settings(self.config, env_file)
            self.assertEqual(settings.api_key, 'synthetic-key')
            self.assertNotIn('UNRELATED_SYNTHETIC_KEY', os.environ)

    def test_keyed_api_path_keeps_own_history_and_versions_prompt(self):
        config = runner.read(self.config)
        config['assignment_schema'] = 'keyed-v2'
        runner.write(self.config, config)
        seen = []

        def completion(body):
            request = json.loads(body['messages'][-1]['content'])
            seen.append(bool(request['known_people']))
            self.assertNotIn('gold-marker', json.dumps(body))
            schema = body['response_format']['json_schema']['schema']
            self.assertEqual(schema['properties']['assignments']['type'], 'object')
            owner = request['known_people'][0]['person_id'] if request['known_people'] else 'new:1'
            content = dict(assignments={c['candidate_id']: dict(owners=[owner], service_contact=False)
                                        for c in request['candidates']})
            return dict(choices=[dict(finish_reason='stop', message=dict(content=json.dumps(content)))])

        with patch.dict(os.environ, {'SYNTHETIC_RUNPOD_TEST_KEY': 'synthetic-key'}), patch.object(
                runner, 'ChatCompletion', return_value=completion):
            self.invoke()
        self.assertEqual(seen, [False, True])
        identity = runner.read(self.run / 'identity.json')
        self.assertEqual(identity['assignment_schema'], 'keyed-v2')
        self.assertNotEqual(identity['prompt_sha256'], hashlib.sha256(runner.PROMPT.encode()).hexdigest())

    def test_parallel_sessions_overlap_without_sharing_history(self):
        snapshot = runner.read(self.package / 'validation/targets/snapshot.json')
        second = json.loads(json.dumps(snapshot['records'][0]))
        second['session_id'] = second['gold']['session_id'] = 'synthetic-probe-two'
        snapshot['records'].append(second)
        runner.write(self.package / 'validation/targets/snapshot.json', snapshot)
        inputs = runner.read(self.package / 'validation/inputs/sessions.json')
        inputs.append(dict(session_id=second['session_id'], messages=second['gold']['messages']))
        runner.write(self.package / 'validation/inputs/sessions.json', inputs)
        ner_file = self.package / 'validation/inputs/ner.jsonl'
        ner_file.write_text(ner_file.read_text(encoding='utf-8') + json.dumps(
            runner.gold_input(second['gold'])) + '\n', encoding='utf-8')
        manifest = runner.read(self.package / 'manifest.json')
        manifest['files'] = {name: runner.sha(self.package / name) for name in manifest['files']}
        runner.write(self.package / 'manifest.json', manifest)
        barrier = threading.Barrier(2, timeout=5)
        observed = {}

        def completion(body):
            request = json.loads(body['messages'][-1]['content'])
            sid = request['message']['session_id'] if 'session_id' in request['message'] else threading.get_ident()
            known = request['known_people']
            observed.setdefault(sid, []).append(bool(known))
            if not known:
                barrier.wait()  # A serial implementation cannot pass this rendezvous.
            owner = known[0]['person_id'] if known else 'new:1'
            return dict(choices=[dict(finish_reason='stop', message=dict(content=json.dumps(dict(
                assignments=[dict(candidate_id=c['candidate_id'], owners=[owner], service_contact=False)
                             for c in request['candidates']]))))])

        with patch.dict(os.environ, {'SYNTHETIC_RUNPOD_TEST_KEY': 'synthetic-key'}), patch.object(
                runner, 'ChatCompletion', side_effect=lambda settings: completion):
            self.invoke('--session-workers', '2')
        self.assertEqual(sorted(observed.values()), [[False, True], [False, True]])
        report = runner.read(self.run / 'baseline-metrics.json')
        self.assertEqual(report['completed'], 2)
        self.assertEqual(report['timing']['fresh_calls'], 4)
        self.assertEqual(report['performance']['session_workers'], 2)
        self.assertGreater(report['performance']['attempt_rps'], 0)

    def test_failed_calls_contribute_to_latency_and_response_coverage(self):
        with patch.dict(os.environ, {'SYNTHETIC_RUNPOD_TEST_KEY': 'synthetic-key'}), patch.object(
                runner, 'ChatCompletion', return_value=lambda body: {'choices': []}):
            self.invoke()
        report = runner.read(self.run / 'baseline-metrics.json')
        self.assertEqual(report['failed'], 1)
        self.assertEqual(report['timing']['fresh_calls'], 1)
        self.assertEqual(report['timing']['response_received'], 1)
        self.assertIsNotNone(report['timing']['p99_seconds'])


if __name__ == '__main__':
    unittest.main()
