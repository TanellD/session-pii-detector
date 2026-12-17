"""Проверки транзакций профильного линкера без загрузки весов."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT)]

from fastapi.testclient import TestClient
from session_pii.app import create_app
from session_pii.components import DetectionResult, EmptyDetector
from session_pii.models import Span
from session_pii.profile_runtime import ProfileRuntime, verify_artifacts
from session_pii.risk import RiskEvaluator
from session_pii.service import Settings
from tools.checkpoint_runtime.profile_decide import DecideProfile


class Detector:
    def detect(self, message):
        return DetectionResult((Span(type='email', start=0, end=len(message.text)),))


class Roles:
    def session(self):
        return Roles()

    def step(self, text, spans):
        return [dict(person_id='speaker', service_contact=False) for _ in spans]


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.calls = []

        def score(texts):
            self.calls.append(texts)
            return [0.9] * len(texts)

        def initialize(runtime):
            runtime.model = DecideProfile(Roles(), score, 0.4, 0)
            return RiskEvaluator()

        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch.object(ProfileRuntime, 'initialize', initialize))
        self.app = create_app(ner=Detector(), regexp=EmptyDetector(), settings=Settings(max_entities=2))
        self.client = self.enterContext(TestClient(self.app))
        self.assertEqual(self.client.get('/readyz').json()['linker_mode'], 'profile')

    def new(self, sid):
        return self.client.post('/v1/sessions', json={'session_id': sid}).json()['session_epoch']

    def send(self, sid, epoch, number):
        return self.client.post('/v1/analyze', json=dict(
            session_id=sid, session_epoch=epoch, expected_state_version=number-1,
            message=dict(message_id=number, text=f'synthetic{number}@example.invalid')))

    def test_isolation_retry_masking_and_reset(self):
        a, b = self.new('a'), self.new('b')
        first = self.send('a', a, 1).json()
        self.assertEqual(self.send('b', b, 1).status_code, 200)
        second = self.send('a', a, 2).json()
        self.assertEqual(second['entities'][0]['person_id'], first['entities'][0]['person_id'])
        self.assertEqual(second, self.send('a', a, 2).json())
        self.assertEqual(self.calls, [['1. [email]\n2. [email]']])
        reset = self.client.post('/v1/sessions/a/reset', json=dict(
            session_epoch=a, expected_state_version=2)).json()
        self.assertEqual(self.send('a', a, 1).status_code, 409)
        self.assertEqual(self.send('a', reset['session_epoch'], 1).status_code, 200)
        self.assertEqual(len(self.calls), 1)

    def test_failure_and_limit_do_not_commit_history(self):
        epoch = self.new('a')
        self.assertEqual(self.send('a', epoch, 1).status_code, 200)
        service = self.app.state.service
        history = service.sessions['a'].linker_state
        with patch.object(service.pipeline.evaluator, 'assess', side_effect=ValueError):
            self.assertEqual(self.send('a', epoch, 2).status_code, 502)
        self.assertIs(service.sessions['a'].linker_state, history)
        self.assertEqual(self.send('a', epoch, 2).status_code, 200)
        self.assertEqual(self.send('a', epoch, 3).status_code, 413)
        self.assertEqual(len(service.sessions['a'].linker_state.facts), 2)
        self.assertEqual([len(batch) for batch in self.calls], [1, 1, 2])

    def test_missing_model_is_not_silently_bypassed(self):
        with self.assertRaisesRegex(ValueError, 'PII_GLINER25_DIR'):
            verify_artifacts()
