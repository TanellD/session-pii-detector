import importlib.util
import json
import time
import unittest
from pathlib import Path
from unittest.mock import patch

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

    def test_profile_filters_shared_owner_lists(self):
        document = {
            "session_id": "shared",
            "messages": [{"text": "1"}, {"text": "2"}],
            "entities": [{"person_id": ["p1", "p2"]}],
        }
        profile = load.profile_matches(document, {"min_people": 2})
        self.assertTrue(profile)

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
        self.assertEqual(stats.sessions_created, 1)
        self.assertEqual(stats.session_create_statuses, {"201": 1})
        report_text = json.dumps(
            {"round_trip": stats.round_trip, "stages": stats.stages}
        )
        self.assertNotIn("source-a", report_text)
        self.assertNotIn("Первое синтетическое", report_text)

    def test_window_stats_keep_tail_out_of_primary_metrics(self):
        stats = load.LiveStats(window_start=100.0, deadline=110.0)
        stats.add_analysis(5.0, {"ner": 2.0}, 200, 109.0, started_at=108.0)
        stats.add_analysis(50.0, {"ner": 20.0}, 200, 111.0, started_at=109.5)
        stats.add_analysis(8.0, {}, 503, 109.5, started_at=109.2)
        stats.add_analysis(80.0, {}, 503, 112.0, started_at=111.0)

        self.assertEqual(stats.window_analysis_requests, 2)
        self.assertEqual(stats.tail_analysis_requests, 2)
        self.assertEqual(stats.window_successful, 1)
        self.assertEqual(stats.tail_successful, 1)
        self.assertEqual(stats.round_trip, [5.0])
        self.assertEqual(stats.tail_round_trip, [50.0])
        self.assertEqual(stats.window_statuses, {"200": 1, "503": 1})
        self.assertEqual(stats.tail_statuses, {"200": 1, "503": 1})
        self.assertEqual(stats.analysis_in_flight_at_deadline(), 1)

        stages = load.report_stages(
            {
                "ner": [1.0],
                "regexp": [0.0],
                "normalization": [0.2],
                "linker": [0.3],
                "risk": [0.4],
                "analysis": [0.9],
            },
            {"linker_mode": "bypass"},
        )
        self.assertEqual(
            set(stages), {"ner", "normalization", "linker(bypass)", "risk", "analysis"}
        )

    def test_duration_continuously_launches_beyond_repetitions(self):
        original = load.run_session

        def fake_run_session(base_url, document, profile, timeout, stats, deadline):
            if deadline is not None and time.perf_counter() >= deadline:
                return "", 0, 0
            stats.task_started()
            try:
                time.sleep(0.025)
                completed_at = time.perf_counter()
                stats.add_analysis(25.0, {"ner": 1.0}, 200, completed_at)
            finally:
                stats.task_completed(time.perf_counter())
            return "synthetic", 1, 200

        load.run_session = fake_run_session
        try:
            stats = load.LiveStats()
            workload = load.run_workload(
                "http://unused",
                [{"messages": [{"text": "synthetic"}]}],
                {"name": "short"},
                concurrency=1,
                repetitions=1,
                duration=0.09,
                rps=0.0,
                timeout=1.0,
                stats=stats,
            )
        finally:
            load.run_session = original

        self.assertGreater(workload["sessions_launched"], 1)
        self.assertGreaterEqual(workload["window_elapsed_seconds"], 0.08)
        self.assertEqual(
            stats.window_successful + stats.tail_successful, stats.successful
        )

    def test_duration_with_rps_continues_launching_until_deadline(self):
        original = load.run_session

        def fake_run_session(base_url, document, profile, timeout, stats, deadline):
            if deadline is not None and time.perf_counter() >= deadline:
                return "", 0, 0
            stats.task_started()
            try:
                time.sleep(0.02)
                completed_at = time.perf_counter()
                stats.add_analysis(20.0, {}, 200, completed_at)
            finally:
                stats.task_completed(time.perf_counter())
            return "synthetic", 1, 200

        load.run_session = fake_run_session
        try:
            stats = load.LiveStats()
            workload = load.run_workload(
                "http://unused",
                [{"messages": [{"text": "synthetic"}]}],
                {"name": "short"},
                concurrency=2,
                repetitions=1,
                duration=0.1,
                rps=40.0,
                timeout=1.0,
                stats=stats,
            )
        finally:
            load.run_session = original

        self.assertGreater(workload["sessions_launched"], 1)
        self.assertGreaterEqual(workload["window_elapsed_seconds"], 0.09)

    def test_warmup_fails_before_measurement_on_session_error(self):
        original = load.run_session

        def failed_session(base_url, document, profile, timeout, stats, deadline=None):
            stats.add_error("create_http_503", analysis_request=False)

        with patch.object(load, "run_session", failed_session):
            with self.assertRaisesRegex(RuntimeError, "Прогрев не прошёл"):
                load.warmup(
                    "http://unused",
                    [{"messages": [{"text": "synthetic"}]}],
                    1,
                    1.0,
                )

    def test_session_creation_status_is_reported_separately(self):
        original = load.http_json

        def overloaded(method, url, payload=None, timeout=10.0):
            return 503, {"error": {"code": "SESSION_CAPACITY_REACHED"}}, {}, 1.0

        with patch.object(load, "http_json", overloaded):
            window_start = time.perf_counter()
            stats = load.LiveStats(
                window_start=window_start, deadline=window_start + 10.0
            )
            load.run_session(
                "http://unused",
                {"messages": [{"text": "synthetic"}]},
                {"name": "short"},
                1.0,
                stats,
            )

        self.assertEqual(stats.session_create_statuses, {"503": 1})
        self.assertEqual(stats.window_session_create_statuses, {"503": 1})
        self.assertEqual(stats.errors, {"create_http_503": 1})

    def test_warmup_reports_success_outside_measurement_window(self):
        original = load.run_session

        def successful_session(
            base_url, document, profile, timeout, stats, deadline=None
        ):
            stats.task_started()
            stats.add_analysis(5.0, {}, 200)
            stats.task_completed()

        with patch.object(load, "run_session", successful_session):
            result = load.warmup(
                "http://unused",
                [{"messages": [{"text": "synthetic"}]}],
                1,
                1.0,
            )

        self.assertEqual(result["sessions_completed"], 1)
        self.assertEqual(result["successful_analysis_requests"], 1)
        self.assertEqual(result["statuses"], {"200": 1})
        self.assertTrue(result["excluded_from_window"])


if __name__ == "__main__":
    unittest.main()
