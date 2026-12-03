"""Схема предотвращает наблюдавшиеся классы ошибок, парсер не чинит ответы."""
import json
from pathlib import Path
import sys
import unittest

import jsonschema

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT)]
from session_pii.components import Fact
from session_pii.gemma_linker import GemmaLinker, GemmaSettings
from session_pii.models import Candidate, Message


class KeyedSchemaTests(unittest.TestCase):
    def setUp(self):
        self.message = Message(message_id=2, text='Макет a@example.invalid')
        self.candidates = (Candidate(type='organization', start=0, end=5),
                           Candidate(type='email', start=6, end=23))
        self.facts = (Fact('first_name', 'Тестимир', 'person-existing', 'e1', 1),)
        self.settings = GemmaSettings(api_key='synthetic', assignment_schema='keyed-v2')
        self.linker = GemmaLinker(self.settings)
        self.schema = self.linker.request(self.message, self.candidates, self.facts)['response_format']['json_schema']['schema']

    def valid(self):
        return dict(assignments=dict(c1=dict(owners=[], service_contact=False),
                                     c2=dict(owners=['person-existing', 'new:2'], service_contact=False)))

    def test_valid_shared_unknown_and_service(self):
        body = self.valid()
        jsonschema.validate(body, self.schema)
        body['assignments']['c2'] = dict(owners=[], service_contact=True)
        jsonschema.validate(body, self.schema)

    def test_observed_failures_are_outside_schema(self):
        invalid = [dict(assignments={}), dict(assignments=dict(c1=dict(owners=[], service_contact=False)))]
        for key, value in [('c1', dict(owners=[], service_contact=True)),
                           ('c2', dict(owners=['new:1'], service_contact=True)),
                           ('c2', dict(owners=['invented-person'], service_contact=False)),
                           ('c2', dict(owners=['new:65'], service_contact=False))]:
            body = self.valid()
            body['assignments'][key] = value
            invalid.append(body)
        body = self.valid()
        body['assignments']['c3'] = dict(owners=[], service_contact=False)
        invalid.append(body)
        for body in invalid:
            with self.subTest(body=body), self.assertRaises(jsonschema.ValidationError):
                jsonschema.validate(body, self.schema)

    def test_parser_preserves_assignments_and_rejects_duplicates(self):
        def completion(content):
            return dict(choices=[dict(finish_reason='stop', message=dict(content=content))])
        linker = GemmaLinker(self.settings, complete=lambda body: completion(json.dumps(self.valid())))
        result = linker.link(self.message, self.candidates, self.facts)
        self.assertEqual(result.person_ids, (None, ('person-existing', 'gemma-m2-p2')))
        for content in ['{"assignments":{}}',
                        '{"assignments":{"c1":{"owners":[],"service_contact":false},"c1":{}}}']:
            with self.subTest(content=content), self.assertRaises(ValueError):
                GemmaLinker(self.settings, complete=lambda body: completion(content)).link(
                    self.message, self.candidates, self.facts)

    def test_array_tuple_preserves_every_candidate_and_semantic_constraints(self):
        linker = GemmaLinker(GemmaSettings(api_key='synthetic', assignment_schema='array-v3'))
        request = linker.request(self.message, self.candidates, self.facts)
        schema = request['response_format']['json_schema']['schema']
        body = dict(assignments=[dict(candidate_id=cid, **row) for cid,row in self.valid()['assignments'].items()])
        jsonschema.validate(body, schema)
        for assignments in [[], body['assignments'][:1], body['assignments'][::-1], body['assignments'] * 2]:
            with self.assertRaises(jsonschema.ValidationError):
                jsonschema.validate(dict(assignments=assignments), schema)
        self.assertEqual(linker.system_prompt, GemmaLinker(GemmaSettings(api_key='synthetic')).system_prompt)

    def test_prompt_ablation_keeps_same_keyed_schema(self):
        requests = [GemmaLinker(GemmaSettings(api_key='synthetic', assignment_schema=mode)).request(
            self.message, self.candidates, self.facts) for mode in ['keyed-v2', 'keyed-v3', 'keyed-v4']]
        self.assertTrue(all(r['response_format'] == requests[0]['response_format'] for r in requests))
        self.assertEqual(len({r['messages'][0]['content'] for r in requests}), 3)


if __name__ == '__main__':
    unittest.main()
