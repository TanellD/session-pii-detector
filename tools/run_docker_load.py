#!/usr/bin/env python3
"""Нагрузочный клиент Docker-сервиса без передачи/сохранения текстов запросов в отчёте."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


class LiveStats:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.started = time.perf_counter()
        self.round_trip: list[float] = []
        self.round_trip_all: list[float] = []
        self.stages: dict[str, list[float]] = {}
        self.statuses: dict[str, int] = {}
        self.errors: dict[str, int] = {}
        self.analysis_requests = 0
        self.successful = 0
        self.timeouts = 0
        self.started_tasks = 0
        self.completed_tasks = 0

    def add_analysis(
        self, round_trip_ms: float, stages: dict[str, float], status: int
    ) -> None:
        key = str(status)
        with self.lock:
            self.analysis_requests += 1
            self.round_trip_all.append(round_trip_ms)
            self.statuses[key] = self.statuses.get(key, 0) + 1
            if status == 200:
                self.successful += 1
                self.round_trip.append(round_trip_ms)
                for name, value in stages.items():
                    self.stages.setdefault(name, []).append(value)

    def add_error(self, kind: str) -> None:
        with self.lock:
            self.analysis_requests += 1
            self.errors[kind] = self.errors.get(kind, 0) + 1
            if kind == "timeout":
                self.timeouts += 1

    def task_started(self) -> None:
        with self.lock:
            self.started_tasks += 1

    def task_completed(self) -> None:
        with self.lock:
            self.completed_tasks += 1

    def live_line(self) -> str:
        with self.lock:
            elapsed = time.perf_counter() - self.started
            p95 = percentile(self.round_trip, 95) if self.round_trip else 0.0
            return (
                f"live elapsed={elapsed:.1f}s requests={self.analysis_requests} "
                f"success={self.successful} timeouts={self.timeouts} p95_roundtrip_ms={p95:.3f}"
            )


def percentile(values: Iterable[float], percent: float) -> float:
    items = sorted(values)
    if not items:
        return 0.0
    if len(items) == 1:
        return float(items[0])
    position = (len(items) - 1) * percent / 100.0
    lower = int(position)
    upper = min(lower + 1, len(items) - 1)
    fraction = position - lower
    return float(items[lower] + (items[upper] - items[lower]) * fraction)


def metric(values: list[float]) -> dict:
    return {
        "p50_ms": round(percentile(values, 50), 3),
        "p95_ms": round(percentile(values, 95), 3),
        "p99_ms": round(percentile(values, 99), 3),
        "max_ms": round(max(values), 3) if values else 0.0,
        "observations": len(values),
        "mean_ms": round(sum(values) / len(values), 3) if values else 0.0,
        "percentile_method": "linear interpolation over sorted observations",
    }


def parse_server_timing(header: str | None) -> dict[str, float]:
    stages: dict[str, float] = {}
    if not header:
        return stages
    for item in header.split(","):
        parts = [part.strip() for part in item.split(";")]
        name = parts[0]
        if not name:
            continue
        for part in parts[1:]:
            if part.startswith("dur="):
                try:
                    stages[name] = float(part.split("=", 1)[1])
                except ValueError:
                    pass
    return stages


def http_json(
    method: str, url: str, payload: dict | None = None, timeout: float = 10.0
):
    body = (
        json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if payload is not None
        else None
    )
    request = Request(
        url,
        data=body,
        method=method,
        headers={"Content-Type": "application/json"} if body is not None else {},
    )
    started = time.perf_counter()
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read()
            elapsed = (time.perf_counter() - started) * 1000.0
            return (
                response.status,
                json.loads(raw) if raw else {},
                dict(response.headers.items()),
                elapsed,
            )
    except HTTPError as error:
        raw = error.read()
        elapsed = (time.perf_counter() - started) * 1000.0
        try:
            body_json = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            body_json = {}
        return (
            error.code,
            body_json,
            dict(error.headers.items()) if error.headers else {},
            elapsed,
        )
    except TimeoutError:
        raise
    except URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise TimeoutError(str(error.reason))
        raise


def wait_ready(base_url: str, timeout_seconds: float) -> dict:
    deadline = time.monotonic() + timeout_seconds
    last_error = None
    while time.monotonic() < deadline:
        try:
            status, payload, _, _ = http_json(
                "GET", base_url.rstrip("/") + "/readyz", timeout=2.0
            )
            if status == 200:
                return payload
            last_error = f"HTTP {status}: {payload.get('status', 'not-ready')}"
        except Exception as error:
            last_error = str(error)
        time.sleep(1.0)
    raise RuntimeError(f"Сервис не готов за {timeout_seconds:.0f}s: {last_error}")


def docker_compose_run(
    compose_files: list[Path], project: str, action: str, timeout: float = 240.0
) -> None:
    command = ["docker", "compose"]
    for compose_file in compose_files:
        command += ["-f", str(compose_file)]
    command += ["-p", project]
    if action == "up":
        command += [
            "up",
            "--build",
            "-d",
            "--wait",
            "--wait-timeout",
            str(int(timeout)),
        ]
    else:
        command += ["down"]
    subprocess.run(command, cwd=ROOT, check=True)


def machine_info() -> dict:
    info = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "machine": platform.machine(),
        "processor": platform.processor(),
    }
    try:
        output = subprocess.run(
            ["docker", "version", "--format", "json"],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if output.returncode == 0 and output.stdout.strip():
            info["docker_version"] = json.loads(output.stdout)
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        pass

    if platform.system() == "Windows":
        try:
            import ctypes

            memory_kb = ctypes.c_ulonglong()
            if ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(
                ctypes.byref(memory_kb)
            ):
                info["physical_memory_bytes"] = memory_kb.value * 1024
        except (AttributeError, OSError):
            pass

    return info


def git_info() -> dict:
    def one(*args: str) -> str:
        try:
            return subprocess.run(
                ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
            ).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return ""

    return {
        "commit": one("rev-parse", "HEAD"),
        "branch": one("branch", "--show-current"),
        "dirty": bool(one("status", "--porcelain")),
    }


def load_documents(path: Path) -> list[dict]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    documents = raw if isinstance(raw, list) else raw.get("sessions", [])
    if not documents:
        raise ValueError("Датасет не содержит сессий")
    return documents


def profile_matches(document: dict, profile: dict) -> bool:
    messages = document.get("messages", [])
    if len(messages) < int(profile.get("min_messages", 0)):
        return False
    if "max_messages" in profile and len(messages) > int(profile["max_messages"]):
        return False
    entities = document.get("entities", [])
    person_ids = {
        e.get("person_id") for e in entities if e.get("person_id") is not None
    }
    if len(person_ids) < int(profile.get("min_people", 0)):
        return False
    if "max_people" in profile and len(person_ids) > int(profile["max_people"]):
        return False
    return True


def select_documents(documents: list[dict], profile: dict, seed: int) -> list[dict]:
    matched = [document for document in documents if profile_matches(document, profile)]
    if not matched:
        count = int(profile.get("synthetic_sessions", 16))
        matched = [
            generate_synthetic_document(profile, index, seed) for index in range(count)
        ]
    rng = random.Random(seed)
    rng.shuffle(matched)
    return matched


def run_session(
    base_url: str, document: dict, profile: dict, timeout: float, stats: LiveStats
) -> tuple[str, int, int]:
    stats.task_started()
    base_url = base_url.rstrip("/")
    synthetic_id = "load-" + uuid4().hex[:24]
    try:
        status, state, _, _ = http_json(
            "POST", base_url + "/v1/sessions", {"session_id": synthetic_id}, timeout
        )
        if status not in (200, 201) or "session_epoch" not in state:
            stats.add_error(f"create_http_{status}")
            return synthetic_id, 0, status

        for message_index, message in enumerate(document.get("messages", []), 1):
            payload = {
                "session_id": synthetic_id,
                "session_epoch": state["session_epoch"],
                "expected_state_version": state["state_version"],
                "message": {
                    "message_id": message_index,
                    "role": "user",
                    "text": message["text"],
                },
            }
            start = time.perf_counter()
            try:
                status, response, headers, _ = http_json(
                    "POST", base_url + "/v1/analyze", payload, timeout
                )
                round_trip = (time.perf_counter() - start) * 1000.0
                stages = {}
                for header_name, header_value in headers.items():
                    if header_name.lower() == "server-timing":
                        stages = parse_server_timing(header_value)
                        break
                stats.add_analysis(round_trip, stages, status)
                if status == 200:
                    state = response
                elif status in (409, 410, 413, 502, 503):
                    pass
            except TimeoutError:
                stats.add_error("timeout")
            except URLError:
                stats.add_error("network_error")
            except Exception:
                stats.add_error("network_error")
        return synthetic_id, len(document.get("messages", [])), 200
    finally:
        stats.task_completed()


def warmup(
    base_url: str, documents: list[dict], warmup_requests: int, timeout: float
) -> None:
    if warmup_requests <= 0:
        return
    for index in range(warmup_requests):
        document = documents[index % len(documents)]
        run_session(base_url, document, {"name": "warmup"}, timeout, LiveStats())


def live_monitor(stats: LiveStats, stop: threading.Event, interval: float) -> None:
    while not stop.wait(interval):
        print(stats.live_line(), flush=True)


def generate_synthetic_document(profile: dict, index: int, seed: int) -> dict:
    message_count = int(profile.get("synthetic_messages", 6))
    people = int(profile.get("synthetic_people", 1))
    fact_count = int(profile.get("synthetic_facts", 2))
    messages = []
    for message_index in range(1, message_count + 1):
        if message_index <= fact_count:
            owner = ((message_index - 1 + index) % people) + 1
            text = f"Synthetic attribute demo-{seed}-{index}-{message_index}@example.invalid belongs to synthetic person {owner}."
        else:
            text = f"Synthetic session {index}, continuation message {message_index} without an additional attribute."
        messages.append({"id": f"m{message_index}", "text": text})
    entities = [
        {"person_id": f"p{(fact_index % people) + 1}"}
        for fact_index in range(fact_count)
    ]
    return {
        "session_id": f"synthetic-{index}",
        "messages": messages,
        "entities": entities,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data/gold_set/session-alerts-v1/sessions.json",
    )
    parser.add_argument(
        "--profiles", type=Path, default=ROOT / "configs/load-profiles.json"
    )
    parser.add_argument(
        "--profile", default="mixed", help="Имя профиля из JSON или short/long/mixed"
    )
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument(
        "--repetitions",
        type=int,
        default=1,
        help="Число проходов всего выбранного корпуса",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=0.0,
        help="Длительность основного прогона в секундах; 0 отключает",
    )
    parser.add_argument(
        "--rps",
        type=float,
        default=0.0,
        help="Интенсивность запуска сессий в секунду; 0 = concurrency",
    )
    parser.add_argument("--warmup-requests", type=int, default=20)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--seed", type=int, default=20261129)
    parser.add_argument("--output", type=Path, default=ROOT / "runs")
    parser.add_argument("--live-interval", type=float, default=5.0)
    parser.add_argument("--compose-up", action="store_true")
    parser.add_argument("--compose-down", action="store_true")
    parser.add_argument("--compose-project", default="pii-load")
    parser.add_argument("--compose-file", action="append", default=[])
    parser.add_argument("--gliner", action="store_true")
    args = parser.parse_args()

    if args.concurrency <= 0:
        parser.error("--concurrency must be positive")
    if args.duration < 0:
        parser.error("--duration must be non-negative")

    compose_files = [ROOT / name for name in args.compose_file]
    if not compose_files:
        compose_files = [ROOT / "compose.yaml"]
    if args.gliner:
        compose_files.append(ROOT / "compose.gliner.yaml")

    documents = load_documents(args.dataset)
    profiles_path = args.profiles
    if profiles_path.exists():
        profile_config = json.loads(profiles_path.read_text(encoding="utf-8"))
        profiles = (
            profile_config
            if isinstance(profile_config, dict) and "profiles" not in profile_config
            else profile_config["profiles"]
        )
    else:
        profiles = {}
    if isinstance(profiles, dict):
        profile = profiles.get(args.profile)
    else:
        profile = next(
            (item for item in profiles if item.get("name") == args.profile), None
        )
    if profile is None:
        raise ValueError(f"Неизвестный профиль: {args.profile}")

    output_root = args.output.resolve()
    run_name = (
        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ") + "-" + args.profile
    )
    output_dir = output_root / run_name
    output_dir.mkdir(parents=True, exist_ok=False)

    compose_started = False
    try:
        if args.compose_up:
            docker_compose_run(compose_files, args.compose_project, "up")
            compose_started = True
        runtime_ready = wait_ready(args.base_url, 240.0)

        selected = select_documents(documents, profile, args.seed)
        warmup(args.base_url, selected, args.warmup_requests, args.timeout)

        if args.duration > 0:
            session_count = (
                max(1, int(args.rps * args.duration))
                if args.rps > 0
                else max(1, args.repetitions * len(selected))
            )
        else:
            session_count = args.repetitions * len(selected)

        tasks: list[dict] = []
        for index in range(session_count):
            document = selected[index % len(selected)]
            tasks.append({"document": document, "profile": profile, "index": index})

        stats = LiveStats()
        stop_live = threading.Event()
        monitor = threading.Thread(
            target=live_monitor,
            args=(stats, stop_live, args.live_interval),
            daemon=True,
        )
        monitor.start()

        run_started = time.perf_counter()
        deadline = run_started + args.duration if args.duration > 0 else None
        with ThreadPoolExecutor(
            max_workers=args.concurrency, thread_name_prefix="load"
        ) as executor:
            futures = []
            if args.rps > 0:
                interval = 1.0 / args.rps
                next_launch = time.perf_counter()
                for task in tasks:
                    now = time.perf_counter()
                    if deadline is not None and now >= deadline:
                        break
                    if now < next_launch:
                        time.sleep(next_launch - now)
                    futures.append(
                        executor.submit(
                            run_session,
                            args.base_url,
                            task["document"],
                            profile,
                            args.timeout,
                            stats,
                        )
                    )
                    next_launch += interval
            else:
                for task in tasks:
                    futures.append(
                        executor.submit(
                            run_session,
                            args.base_url,
                            task["document"],
                            profile,
                            args.timeout,
                            stats,
                        )
                    )
            for _ in as_completed(futures):
                pass
        elapsed = time.perf_counter() - run_started
        stop_live.set()

        result = {
            "schema_version": "docker-load-v1",
            "run": {
                "name": run_name,
                "started_at": datetime.now(timezone.utc).isoformat(),
                "elapsed_seconds": round(elapsed, 3),
                "duration_requested_seconds": args.duration,
                "warmup_requests": args.warmup_requests,
            },
            "git": git_info(),
            "machine": machine_info(),
            "command": " ".join(sys.argv),
            "dataset": {
                "path": str(args.dataset.resolve()),
                "sha256": hashlib.sha256(args.dataset.read_bytes()).hexdigest(),
                "sessions": len(documents),
                "selected_sessions": len(selected),
            },
            "config": {
                "base_url": args.base_url,
                "profile": profile,
                "concurrency": args.concurrency,
                "repetitions": args.repetitions,
                "rps": args.rps,
                "timeout_seconds": args.timeout,
                "seed": args.seed,
                "compose_started": args.compose_up,
                "compose_down_requested": args.compose_down,
                "compose_project": args.compose_project,
                "compose_files": [str(path) for path in compose_files],
                "runtime_ready": runtime_ready,
            },
            "latency": {
                "client_round_trip_successful": metric(stats.round_trip),
                "client_round_trip_all_responses": metric(stats.round_trip_all),
                "stages_successful": {
                    name: metric(values)
                    for name, values in sorted(stats.stages.items())
                },
            },
            "throughput": {
                "completed_analysis_requests": stats.analysis_requests,
                "successful_analysis_requests": stats.successful,
                "analysis_requests_per_second": (
                    round(stats.successful / elapsed, 3) if elapsed else 0.0
                ),
                "completed_sessions": stats.completed_tasks,
            },
            "errors": {
                "statuses": dict(
                    sorted(stats.statuses.items(), key=lambda item: item[0])
                ),
                "other": dict(sorted(stats.errors.items(), key=lambda item: item[0])),
                "timeouts": stats.timeouts,
            },
        }

        output_path = output_dir / "report.json"
        output_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(
            json.dumps(
                {
                    "status": "completed",
                    "report": str(output_path),
                    "latency": result["latency"],
                    "throughput": result["throughput"],
                    "errors": result["errors"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    finally:
        if args.compose_down and compose_started:
            docker_compose_run(compose_files, args.compose_project, "down")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (
        KeyboardInterrupt,
        RuntimeError,
        ValueError,
        subprocess.CalledProcessError,
    ) as error:
        print(
            json.dumps({"status": "failed", "error": str(error)}, ensure_ascii=False),
            file=sys.stderr,
        )
        raise SystemExit(1)
