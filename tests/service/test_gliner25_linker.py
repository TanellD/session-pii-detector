"""Контракт локального GLiNER2.5 без скачивания весов."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
from session_pii.components import DetectionResult, EmptyDetector, Fact
from session_pii.gliner25_linker import CUTOFF, GLiNER25Linker, masked_sentences
from session_pii.linker_runtime import runtime_linker
from session_pii.models import Candidate, Message, Span, Verdict
from session_pii.pipeline import Pipeline


class GLiNER25Tests(unittest.TestCase):
    def test_mask_targets_and_boundaries(self):
        text = "Вопрос. Первый Тестомир, второй Макетослав. Конец."
        spans = [Candidate(type="person", start=text.index(v), end=text.index(v)+len(v))
                 for v in ("Тестомир", "Макетослав")]
        self.assertEqual(list(masked_sentences(text, spans)),
                         ["Первый [person], второй person.", "Первый person, второй [person]."])

    def test_same_message_and_threshold(self):
        message = Message(message_id=1, text="Тестомир Макетослав")
        spans = (Candidate(type="person", start=0, end=8), Candidate(type="person", start=9, end=19))
        for score, owner in ((CUTOFF, "p0"), (CUTOFF-.01, "p1")):
            result = GLiNER25Linker(lambda q: [score]).link(message, spans, ())
            self.assertEqual(result.person_ids, ("p0", owner))

    def test_ranking_and_bad_outputs(self):
        message = Message(message_id=4, text="Тестомир")
        spans = (Candidate(type="person", start=0, end=8),)
        facts = tuple(Fact("person", "Тестомир", pid, str(i), i, linker_evidence="[person]")
                      for i, pid in enumerate(("p0", "p1", "p0"), 1))
        for scores, owner in (([.2, .6, .7], "p0"), ([.2, .8, .7], "p1"), ([.1]*3, "p2")):
            self.assertEqual(GLiNER25Linker(lambda q: scores).link(message, spans, facts).person_ids, (owner,))
        for bad in ([float("nan")]*3, [], [1]*4):
            with self.assertRaises(ValueError):
                GLiNER25Linker(lambda q: bad).link(message, spans, facts)

    def test_pipeline_keeps_evidence_in_session(self):
        class Detector:
            def detect(self, message):
                return DetectionResult((Span(type="person", start=0, end=8),))
        calls = []
        def score(texts):
            calls.extend(texts)
            return [.7]
        pipe = Pipeline(Detector(), EmptyDetector(), GLiNER25Linker(score))
        msg = Message(message_id=1, text="Тестомир здесь.")
        one = pipe.process(msg, (), Verdict())
        two = pipe.process(Message(message_id=2, text="Пробомир"), one.facts, one.verdict)
        self.assertEqual(two.entities[0].person_id, one.entities[0].person_id)
        pipe.process(msg, (), Verdict())
        self.assertEqual(calls, ["1. [person] здесь.\n2. [person]"])
        self.assertNotIn("linker_evidence", one.entities[0].model_dump())

    def test_explicit_configuration(self):
        with patch.dict(os.environ, {"PII_LINKER_MODE": "gliner25", "PII_GLINER25_DIR": "",
                                     "PII_LINKER_FALLBACK": "error"}):
            with self.assertRaisesRegex(ValueError, "PII_GLINER25_DIR"):
                runtime_linker()
