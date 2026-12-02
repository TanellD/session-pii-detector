"""Контракт сменного линкера, отсутствие gold во входе и восстановление записи."""

# ruff: noqa: E402

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "src"))

from cheap_linker_baselines import all_unknown, context_rules, one_person
from run_linker_benchmark import FrozenDetector, gold_input, write
from run_service_session_baselines import replay as replay_service_strategies
from session_pii.components import EmptyDetector
from session_pii.gemma_linker import GemmaLinker, GemmaSettings
from session_pii.models import Message, Verdict
from session_pii.pipeline import Pipeline
from session_pii.risk import RiskEvaluator


class LinkerBenchmarkTests(unittest.TestCase):
    def test_rules_keep_shared_personal_contact_and_service_contact_separate(self):
        phone = "+7 (000) 000-00-15"
        email = "desk@example.invalid"
        text = f"Я и Макетимир пользуемся общим личным телефоном {phone}. Почта поддержки {email}."
        request = {
            "message": {"message_id": 3, "text": text},
            "previous_messages": [{"message_id": 1, "text": "Меня зовут Пробомир."}],
            "known_people": [
                {"person_id": "p1", "facts": [
                    {"type": "first_name", "value": "Пробомир", "message_id": 1}
                ]},
                {"person_id": "p2", "facts": [
                    {"type": "first_name", "value": "Макетимир", "message_id": 2}
                ]},
            ],
            "candidates": [
                {"candidate_id": "c1", "type": "phone", "start": text.index(phone),
                 "end": text.index(phone) + len(phone), "value": phone},
                {"candidate_id": "c2", "type": "email", "start": text.index(email),
                 "end": text.index(email) + len(email), "value": email},
            ],
        }
        self.assertEqual(context_rules(request)["assignments"], [
            {"candidate_id": "c1", "owners": ["p1", "p2"], "service_contact": False},
            {"candidate_id": "c2", "owners": [], "service_contact": True},
        ])

    def test_service_baselines_share_one_linker_pass(self):
        from evaluate_random_linker import ReferenceDetector, ReferenceLinker

        phone = "+7 (000) 000-00-15"
        email = "example@example.invalid"
        doc = {
            "session_id": "strategies",
            "messages": [{"id": "m1", "text": phone}, {"id": "m2", "text": email}],
            "entities": [
                {"message_id": "m1", "type": "phone", "start": 0, "end": len(phone),
                 "person_id": "one"},
                {"message_id": "m2", "type": "email", "start": 0, "end": len(email),
                 "person_id": "other"},
            ],
        }
        linker = ReferenceLinker(doc, "ordinary")
        with patch.object(linker, 'link', wraps=linker.link) as linked:
            results = replay_service_strategies(
                doc, ReferenceDetector(doc), linker, RiskEvaluator()
            )
        self.assertEqual(linked.call_count, 2)
        self.assertIsNone(results["message_only"]["t_pred"])
        self.assertIsNone(results["per_person"]["t_pred"])
        self.assertEqual(results["pooled_known_owners"]["t_pred"], 2)

    def test_gold_candidates_exclude_owners_and_labels(self):
        doc = dict(session_id='synthetic-unit', messages=[dict(id='m1', text='Макетимир')],
                   entities=[dict(message_id='m1', start=0, end=9, type='first_name', person_id='hidden-owner')])
        value = gold_input(doc)
        self.assertNotIn('hidden-owner', json.dumps(value))
        self.assertEqual(FrozenDetector(value).detect(Message(message_id=1, text='Макетимир')).spans[0].type, 'first_name')

    def test_runtime_request_uses_own_previous_owner(self):
        requests = []
        def complete(body):
            request = json.loads(body['messages'][-1]['content'])
            requests.append(request)
            return dict(choices=[dict(finish_reason='stop', message=dict(content=json.dumps(one_person(request))))])
        linker = GemmaLinker(GemmaSettings(api_key='unused', base_url='http://localhost'), complete=complete)
        detector = FrozenDetector(dict(messages=[dict(text='Макетимир', complete=True, reasons=[],
            spans=[dict(type='first_name', start=0, end=9)]), dict(text='Пробов', complete=True, reasons=[],
            spans=[dict(type='last_name', start=0, end=6)])]))
        pipeline = Pipeline(detector, EmptyDetector(), linker)
        first_message = Message(message_id=1, text='Макетимир')
        first = pipeline.process(first_message, (), Verdict())
        second = pipeline.process(Message(message_id=2, text='Пробов'), first.facts, first.verdict,
                                  previous_messages=(first_message,))
        self.assertEqual(first.entities[0].person_id, second.entities[0].person_id)
        self.assertEqual(requests[0]['known_people'], [])
        self.assertEqual(requests[1]['known_people'][0]['person_id'], first.entities[0].person_id)
        self.assertEqual(len(requests[1]['previous_messages']), 1)
        self.assertNotIn('expected_first_alert', requests[1])
        self.assertEqual(all_unknown(requests[1])['assignments'][0]['owners'], [])

    def test_transient_windows_file_lock_is_retried(self):
        original = Path.replace
        count = 0
        def locked_once(path, target):
            nonlocal count
            count += 1
            if count == 1:
                raise PermissionError('synthetic lock')
            return original(path, target)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)/'status.json'
            with patch.object(Path, 'replace', locked_once), patch('run_linker_benchmark.time.sleep'):
                write(target, {'complete': True})
            self.assertEqual(json.loads(target.read_text()), {'complete': True})
            self.assertEqual(count, 2)


if __name__ == '__main__':
    unittest.main()
