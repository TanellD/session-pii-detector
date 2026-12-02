"""Проверяем контрфактическую группировку фактов без моделей и данных."""

from pathlib import Path
from types import SimpleNamespace
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from evaluate_accumulation_benchmark import alert_reason


def owners(value):
    return () if value is None else (value,) if isinstance(value, str) else value


def fact(kind, owner, service=False):
    return SimpleNamespace(type=kind, person_id=owner, service_contact=service)


class ContactEvaluator:
    def assess(self, facts, unknown=False):
        kinds = {f.type for f in facts if not f.service_contact}
        return SimpleNamespace(
            rules=("combination_rule",)
            if not unknown and {"phone", "email"} <= kinds
            else ()
        )


class AccumulationTests(unittest.TestCase):
    def test_pooled_profile_can_mix_distinct_people(self):
        facts = [fact("phone", "p1"), fact("email", "p2")]
        self.assertIsNone(alert_reason(facts, ContactEvaluator(), owners))
        self.assertEqual(
            alert_reason(facts, ContactEvaluator(), owners, pooled=True),
            "combination_rule",
        )

    def test_unknown_is_not_silently_merged_with_known_person(self):
        facts = [fact("phone", "p1"), fact("email", None)]
        self.assertIsNone(alert_reason(facts, ContactEvaluator(), owners, pooled=True))

    def test_joint_owner_and_service_contact(self):
        facts = [fact("phone", ("p1", "p2")), fact("email", "p2")]
        self.assertEqual(
            alert_reason(facts, ContactEvaluator(), owners), "combination_rule"
        )
        facts[0] = fact("phone", ("p1", "p2"), service=True)
        self.assertIsNone(alert_reason(facts, ContactEvaluator(), owners))


if __name__ == "__main__":
    unittest.main()
