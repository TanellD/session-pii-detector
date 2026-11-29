import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "docker_load", ROOT / "tools/run_docker_load.py"
)
load = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(load)


class DockerLoadGeneratorTests(unittest.TestCase):
    def test_percentile_and_metric(self):
        values = [10.0, 20.0, 30.0, 40.0]
        self.assertEqual(load.percentile(values, 50), 25.0)
        metric = load.metric(values)
        self.assertEqual(metric["observations"], 4)
        self.assertEqual(metric["p50_ms"], 25.0)

    def test_server_timing_parser(self):
        header = "ner;dur=12.500, regexp;dur=0.000, normalization;dur=1.250, linker;dur=3.0, risk;dur=0.500, analysis;dur=17.000, linker_wait;dur=2.100, linker_external;dur=0.900"
        stages = load.parse_server_timing(header)
        self.assertEqual(stages["ner"], 12.5)
        self.assertEqual(stages["regexp"], 0.0)
        self.assertEqual(stages["linker_external"], 0.9)

    def test_profile_filters_lengths_and_people(self):
        documents = [
            {
                "session_id": "a",
                "messages": [{"text": "1"}, {"text": "2"}, {"text": "3"}],
                "entities": [{"person_id": "p1"}],
            },
            {
                "session_id": "b",
                "messages": [{"text": str(i)} for i in range(7)],
                "entities": [{"person_id": "p1"}, {"person_id": "p2"}],
            },
        ]
        short = load.select_documents(
            documents, {"name": "short", "max_messages": 3}, 1
        )
        long = load.select_documents(documents, {"name": "long", "min_messages": 6}, 1)
        owners = load.select_documents(
            documents, {"name": "multi_owner", "min_people": 2}, 1
        )
        self.assertEqual([d["session_id"] for d in short], ["a"])
        self.assertEqual([d["session_id"] for d in long], ["b"])
        self.assertEqual([d["session_id"] for d in owners], ["b"])

    def test_session_payload_keeps_message_order_and_no_text_in_report_fields(self):
        calls = []
        original = load.http_json

        def fake(method, url, payload=None, timeout=10.0):
            calls.append((method, url, payload))
            if url.endswith("/v1/sessions"):
                return (
                    201,
                    {
                        "session_id": "load-synthetic",
                        "session_epoch": "epoch-1",
                        "state_version": 0,
                    },
                    {},
                    1.0,
                )
            state = {
                "session_id": "load-synthetic",
                "session_epoch": "epoch-1",
                "state_version": payload["expected_state_version"] + 1,
            }
            return (
                200,
                state,
                {"Server-Timing": "ner;dur=1.0, regexp;dur=0.0, analysis;dur=2.0"},
                2.0,
            )

        load.http_json = fake
        try:
            document = {
                "session_id": "source-a",
                "messages": [
                    {"id": "m1", "text": "Первое синтетическое сообщение"},
                    {"id": "m2", "text": "Второе синтетическое сообщение"},
                ],
            }
            stats = load.LiveStats()
            load.run_session(
                "http://127.0.0.1:8000", document, {"name": "test"}, 10.0, stats
            )
        finally:
            load.http_json = original
        analyze_calls = [call for call in calls if call[1].endswith("/v1/analyze")]
        self.assertEqual(
            [call[2]["message"]["message_id"] for call in analyze_calls], [1, 2]
        )
        self.assertEqual(stats.successful, 2)
        report_text = json.dumps(
            {"round_trip": stats.round_trip, "stages": stats.stages}
        )
        self.assertNotIn("source-a", report_text)
        self.assertNotIn("Первое синтетическое", report_text)


if __name__ == "__main__":
    unittest.main()
