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
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


class LiveStats:
    def __init__(
        self, window_start: float | None = None, deadline: float | None = None
    ) -> None:
        self.lock = threading.Lock()
        self.started = time.perf_counter()
        self.window_start = window_start
        self.deadline = deadline
        self.round_trip: list[float] = []
        self.round_trip_all: list[float] = []
        self.tail_round_trip: list[float] = []
        self.tail_round_trip_all: list[float] = []
        self.stages: dict[str, list[float]] = {}
        self.tail_stages: dict[str, list[float]] = {}
        self.statuses: dict[str, int] = {}
        self.window_statuses: dict[str, int] = {}
        self.tail_statuses: dict[str, int] = {}
        self.errors: dict[str, int] = {}
        self.window_errors: dict[str, int] = {}
        self.tail_errors: dict[str, int] = {}
        self.session_create_statuses: dict[str, int] = {}
        self.window_session_create_statuses: dict[str, int] = {}
        self.tail_session_create_statuses: dict[str, int] = {}
        self.analysis_requests = 0
        self.window_analysis_requests = 0
        self.tail_analysis_requests = 0
        self.successful = 0
        self.window_successful = 0
        self.tail_successful = 0
        self.timeouts = 0
        self.started_tasks = 0
        self.completed_tasks = 0
        self.sessions_created = 0
        self.sessions_completed_after_deadline = 0
        self.session_started_at: list[float] = []
        self.session_completed_at: list[float] = []
        self.analysis_started_at: list[float] = []
        self.analysis_completed_at: list[float] = []

    def add_analysis(
        self,
        round_trip_ms: float,
        stages: dict[str, float],
        status: int,
        completed_at: float | None = None,
        started_at: float | None = None,
    ) -> None:
        key = str(status)
        completed_at = completed_at or time.perf_counter()
        with self.lock:
            if started_at is not None:
                self.analysis_started_at.append(started_at)
                self.analysis_completed_at.append(completed_at)
            self.analysis_requests += 1
            self.statuses[key] = self.statuses.get(key, 0) + 1
            in_window = self.window_start is None or completed_at <= (
                self.deadline or float("inf")
            )
            if in_window:
                self.window_analysis_requests += 1
                self.window_statuses[key] = self.window_statuses.get(key, 0) + 1
                self.round_trip_all.append(round_trip_ms)
            else:
                self.tail_analysis_requests += 1
                self.tail_statuses[key] = self.tail_statuses.get(key, 0) + 1
                self.tail_round_trip_all.append(round_trip_ms)
            if status == 200:
                self.successful += 1
                if in_window:
                    self.window_successful += 1
                    self.round_trip.append(round_trip_ms)
                    for name, value in stages.items():
                        self.stages.setdefault(name, []).append(value)
                else:
                    self.tail_successful += 1
                    self.tail_round_trip.append(round_trip_ms)
                    for name, value in stages.items():
                        self.tail_stages.setdefault(name, []).append(value)

    def add_error(
        self,
        kind: str,
        completed_at: float | None = None,
        analysis_request: bool = True,
        started_at: float | None = None,
    ) -> None:
        completed_at = completed_at or time.perf_counter()
        with self.lock:
            self.errors[kind] = self.errors.get(kind, 0) + 1
            in_window = self.window_start is None or completed_at <= (
                self.deadline or float("inf")
            )
            target = self.window_errors if in_window else self.tail_errors
            target[kind] = target.get(kind, 0) + 1
            if analysis_request:
                if started_at is not None:
                    self.analysis_started_at.append(started_at)
                    self.analysis_completed_at.append(completed_at)
                self.analysis_requests += 1
                if in_window:
                    self.window_analysis_requests += 1
                else:
                    self.tail_analysis_requests += 1
            if kind == "timeout":
                self.timeouts += 1

    def add_session_create_status(
        self, status: int, completed_at: float | None = None, created: bool = False
    ) -> None:
        completed_at = completed_at or time.perf_counter()
        key = str(status)
        with self.lock:
            self.session_create_statuses[key] = (
                self.session_create_statuses.get(key, 0) + 1
            )
            in_window = self.window_start is None or completed_at <= (
                self.deadline or float("inf")
            )
            target = (
                self.window_session_create_statuses
                if in_window
                else self.tail_session_create_statuses
            )
            target[key] = target.get(key, 0) + 1
            if created:
                self.sessions_created += 1

    def task_started(self) -> None:
        with self.lock:
            self.started_tasks += 1
            self.session_started_at.append(time.perf_counter())

    def task_completed(self, completed_at: float | None = None) -> None:
        completed_at = completed_at or time.perf_counter()
        with self.lock:
            self.completed_tasks += 1
            self.session_completed_at.append(completed_at)
            if self.deadline is not None and completed_at > self.deadline:
                self.sessions_completed_after_deadline += 1

    def active_tasks(self) -> int:
        with self.lock:
            return self.started_tasks - self.completed_tasks

    def tasks_in_flight_at_deadline(self) -> int:
        if self.deadline is None:
            return 0
        with self.lock:
            started = sum(value <= self.deadline for value in self.session_started_at)
            completed = sum(
                value <= self.deadline for value in self.session_completed_at
            )
            return max(0, started - completed)

    def analysis_in_flight_at_deadline(self) -> int:
        if self.deadline is None:
            return 0
        with self.lock:
            return sum(
                started <= self.deadline < completed
                for started, completed in zip(
                    self.analysis_started_at, self.analysis_completed_at
                )
            )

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
    try:
        output = subprocess.run(
            ["docker", "info", "--format", "{{json .}}"],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if output.returncode == 0 and output.stdout.strip():
            daemon = json.loads(output.stdout)
            info["docker_daemon"] = {
                "cpus": daemon.get("NCPU"),
                "memory_bytes": daemon.get("MemTotal"),
                "operating_system": daemon.get("OperatingSystem"),
            }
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


def container_info(compose_files: list[Path], project: str) -> dict:
    command = ["docker", "compose"]
    for compose_file in compose_files:
        command += ["-f", str(compose_file)]
    command += ["-p", project, "ps", "-q", "pii-service"]
    try:
        listed = subprocess.run(
            command, cwd=ROOT, check=False, capture_output=True, text=True, timeout=10
        )
        container_id = listed.stdout.strip().splitlines()[0]
        inspected = subprocess.run(
            ["docker", "inspect", "--format", "{{json .HostConfig}}", container_id],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        host_config = json.loads(inspected.stdout)
        environment = subprocess.run(
            ["docker", "inspect", "--format", "{{json .Config.Env}}", container_id],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        env = {}
        for item in json.loads(environment.stdout):
            key, separator, value = item.partition("=")
            if separator and key in {
                "PII_TORCH_THREADS",
                "PII_MAX_INFLIGHT",
                "PII_MAX_SESSIONS",
                "PII_TTL_SECONDS",
            }:
                env[key] = value
        return {
            "memory_limit_bytes": host_config.get("Memory"),
            "memory_swap_bytes": host_config.get("MemorySwap"),
            "nano_cpus": host_config.get("NanoCpus"),
            "cpu_quota": host_config.get("CpuQuota"),
            "cpu_period": host_config.get("CpuPeriod"),
            "cpuset_cpus": host_config.get("CpusetCpus"),
            "environment": env,
        }
    except (
        IndexError,
        OSError,
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired,
        json.JSONDecodeError,
    ):
        return {}


def report_stages(stages: dict[str, list[float]], runtime_ready: dict) -> dict:
    linker_mode = runtime_ready.get("linker_mode", "unknown")
    renamed = {}
    for name in ("ner", "normalization", "linker", "risk", "analysis"):
        values = stages.get(name)
        if values:
            key = f"linker({linker_mode})" if name == "linker" else name
            renamed[key] = metric(values)
    return renamed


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
    person_ids = set()
    for entity in entities:
        person_id = entity.get("person_id")
        if isinstance(person_id, list):
            person_ids.update(owner for owner in person_id if owner is not None)
        elif person_id is not None:
            person_ids.add(person_id)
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
    base_url: str,
    document: dict,
    profile: dict,
    timeout: float,
    stats: LiveStats,
    deadline: float | None = None,
) -> tuple[str, int, int]:
    if deadline is not None and time.perf_counter() >= deadline:
        return "", 0, 0
    stats.task_started()
    base_url = base_url.rstrip("/")
    synthetic_id = "load-" + uuid4().hex[:24]
    try:
        try:
            status, state, _, _ = http_json(
                "POST",
                base_url + "/v1/sessions",
                {"session_id": synthetic_id},
                timeout,
            )
            stats.add_session_create_status(
                status,
                completed_at=time.perf_counter(),
                created=status in (200, 201) and "session_epoch" in state,
            )
        except TimeoutError:
            stats.add_error("timeout", analysis_request=False)
            return synthetic_id, 0, 0
        except URLError:
            stats.add_error("network_error", analysis_request=False)
            return synthetic_id, 0, 0
        except Exception:
            stats.add_error("network_error", analysis_request=False)
            return synthetic_id, 0, 0
        if status not in (200, 201) or "session_epoch" not in state:
            error = (
                f"create_http_{status}"
                if status not in (200, 201)
                else "create_invalid_response"
            )
            stats.add_error(error, analysis_request=False)
            return synthetic_id, 0, status

        for message_index, message in enumerate(document.get("messages", []), 1):
            if deadline is not None and time.perf_counter() >= deadline:
                break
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
                stats.add_analysis(
                    round_trip,
                    stages,
                    status,
                    completed_at=time.perf_counter(),
                    started_at=start,
                )
                if status == 200:
                    state = response
                elif status in (409, 410, 413, 502, 503):
                    pass
            except TimeoutError:
                stats.add_error(
                    "timeout", completed_at=time.perf_counter(), started_at=start
                )
            except URLError:
                stats.add_error(
                    "network_error", completed_at=time.perf_counter(), started_at=start
                )
            except Exception:
                stats.add_error(
                    "network_error", completed_at=time.perf_counter(), started_at=start
                )
        return synthetic_id, len(document.get("messages", [])), 200
    finally:
        stats.task_completed(time.perf_counter())


def run_workload(
    base_url: str,
    selected: list[dict],
    profile: dict,
    concurrency: int,
    repetitions: int,
    duration: float,
    rps: float,
    timeout: float,
    stats: LiveStats,
) -> dict:
    window_start = time.perf_counter()
    deadline = window_start + duration if duration > 0 else None
    stats.window_start = window_start
    stats.deadline = deadline
    session_limit = repetitions * len(selected) if deadline is None else None
    next_launch = window_start
    launched = 0
    pending = set()

    with ThreadPoolExecutor(
        max_workers=concurrency, thread_name_prefix="load"
    ) as executor:
        while True:
            now = time.perf_counter()
            can_launch = (
                (deadline is None or now < deadline)
                and (session_limit is None or launched < session_limit)
                and len(pending) < concurrency
                and (rps <= 0 or now >= next_launch)
            )
            if can_launch:
                document = selected[launched % len(selected)]
                pending.add(
                    executor.submit(
                        run_session,
                        base_url,
                        document,
                        profile,
                        timeout,
                        stats,
                        deadline,
                    )
                )
                launched += 1
                if rps > 0:
                    next_launch = max(next_launch + 1.0 / rps, now + 1.0 / rps)
                continue

            completed = {future for future in pending if future.done()}
            for future in completed:
                future.result()
            pending.difference_update(completed)
            now = time.perf_counter()

            window_closed = deadline is not None and now >= deadline
            finite_work_done = (
                session_limit is not None and launched >= session_limit and not pending
            )
            if window_closed and not pending:
                break
            if finite_work_done:
                break

            if pending:
                wake_at = None if window_closed else deadline
                if not window_closed and rps > 0 and len(pending) < concurrency:
                    wake_at = min(wake_at, next_launch) if wake_at else next_launch
                wait_seconds = max(0.0, wake_at - now) if wake_at is not None else None
                if wait_seconds is not None and wait_seconds == 0:
                    continue
                done, _ = wait(
                    pending, timeout=wait_seconds, return_when=FIRST_COMPLETED
                )
                for future in done:
                    future.result()
                pending.difference_update(done)
            else:
                wake_at = deadline if deadline is not None else None
                if rps > 0 and (session_limit is None or launched < session_limit):
                    wake_at = min(wake_at, next_launch) if wake_at else next_launch
                if wake_at is None:
                    break
                time.sleep(max(0.0, wake_at - now))

    finished_at = time.perf_counter()
    actual_window = (
        min(finished_at, deadline) - window_start
        if deadline is not None
        else finished_at - window_start
    )
    return {
        "window_start": window_start,
        "deadline": deadline,
        "window_elapsed_seconds": max(0.0, actual_window),
        "elapsed_seconds": finished_at - window_start,
        "drain_seconds": max(0.0, finished_at - deadline) if deadline else 0.0,
        "sessions_launched": launched,
        "sessions_in_flight_at_deadline": stats.tasks_in_flight_at_deadline(),
        "analysis_requests_in_flight_at_deadline": (
            stats.analysis_in_flight_at_deadline()
        ),
    }


def warmup(
    base_url: str, documents: list[dict], warmup_sessions: int, timeout: float
) -> dict:
    started_at = time.perf_counter()
    result = {
        "sessions_requested": warmup_sessions,
        "sessions_completed": 0,
        "analysis_requests": 0,
        "successful_analysis_requests": 0,
        "statuses": {},
        "session_create_statuses": {},
        "errors": {},
        "excluded_from_window": True,
    }
    if warmup_sessions <= 0:
        result["elapsed_seconds"] = 0.0
        return result
    for index in range(warmup_sessions):
        document = documents[index % len(documents)]
        stats = LiveStats()
        run_session(base_url, document, {"name": "warmup"}, timeout, stats)
        expected_requests = len(document.get("messages", []))
        if stats.successful != expected_requests or stats.errors:
            raise RuntimeError(
                "Прогрев не прошёл: сессия "
                f"{index + 1}, ожидалось успешных /v1/analyze: {expected_requests}, "
                f"получено: {stats.successful}; statuses={stats.statuses}, "
                f"errors={stats.errors}"
            )
        result["sessions_completed"] += 1
        result["analysis_requests"] += stats.analysis_requests
        result["successful_analysis_requests"] += stats.successful
        for status, count in stats.statuses.items():
            result["statuses"][status] = result["statuses"].get(status, 0) + count
        for status, count in stats.session_create_statuses.items():
            result["session_create_statuses"][status] = (
                result["session_create_statuses"].get(status, 0) + count
            )
        for kind, count in stats.errors.items():
            result["errors"][kind] = result["errors"].get(kind, 0) + count
    result["elapsed_seconds"] = round(time.perf_counter() - started_at, 3)
    return result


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
    parser.add_argument(
        "--warmup-requests",
        "--warmup-sessions",
        dest="warmup_sessions",
        type=int,
        default=20,
        help="Число последовательных сессий прогрева (алиас --warmup-requests)",
    )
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
        compose_files = [ROOT / "compose.runtime.yaml"]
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
        warmup_report = warmup(
            args.base_url, selected, args.warmup_sessions, args.timeout
        )

        stats = LiveStats()
        stop_live = threading.Event()
        monitor = threading.Thread(
            target=live_monitor,
            args=(stats, stop_live, args.live_interval),
            daemon=True,
        )
        monitor.start()

        run_started_at = datetime.now(timezone.utc).isoformat()
        workload = run_workload(
            args.base_url,
            selected,
            profile,
            args.concurrency,
            args.repetitions,
            args.duration,
            args.rps,
            args.timeout,
            stats,
        )
        stop_live.set()

        result = {
            "schema_version": "docker-load-v3",
            "run": {
                "name": run_name,
                "started_at": run_started_at,
                "elapsed_seconds": round(workload["elapsed_seconds"], 3),
                "window_elapsed_seconds": round(workload["window_elapsed_seconds"], 3),
                "drain_seconds": round(workload["drain_seconds"], 3),
                "duration_requested_seconds": args.duration,
                "warmup_sessions": args.warmup_sessions,
                "sessions_launched": workload["sessions_launched"],
                "sessions_in_flight_at_deadline": workload[
                    "sessions_in_flight_at_deadline"
                ],
                "analysis_requests_in_flight_at_deadline": workload[
                    "analysis_requests_in_flight_at_deadline"
                ],
                "sessions_completed_after_deadline": (
                    stats.sessions_completed_after_deadline
                ),
            },
            "git": git_info(),
            "machine": machine_info(),
            "docker_container": container_info(compose_files, args.compose_project),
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
                "runtime_parameters": runtime_ready.get("settings", {}),
                "compose_started": args.compose_up,
                "compose_down_requested": args.compose_down,
                "compose_project": args.compose_project,
                "compose_files": [str(path) for path in compose_files],
                "runtime_ready": runtime_ready,
            },
            "warmup": warmup_report,
            "latency": {
                "client_round_trip_successful": metric(stats.round_trip),
                "client_round_trip_all_responses": metric(stats.round_trip_all),
                "stages_successful": {**report_stages(stats.stages, runtime_ready)},
                "tail_client_round_trip_successful": metric(stats.tail_round_trip),
                "tail_client_round_trip_all_responses": metric(
                    stats.tail_round_trip_all
                ),
                "tail_stages_successful": {
                    **report_stages(stats.tail_stages, runtime_ready)
                },
            },
            "throughput": {
                "sessions_created": stats.sessions_created,
                "completed_analysis_requests": stats.analysis_requests,
                "window_completed_analysis_requests": stats.window_analysis_requests,
                "tail_analysis_requests": stats.tail_analysis_requests,
                "successful_analysis_requests": stats.window_successful,
                "tail_successful_analysis_requests": stats.tail_successful,
                "analysis_requests_per_second": (
                    round(
                        stats.window_successful / workload["window_elapsed_seconds"],
                        3,
                    )
                    if workload["window_elapsed_seconds"]
                    else 0.0
                ),
                "session_tasks_completed": stats.completed_tasks,
            },
            "errors": {
                "session_create_statuses": dict(
                    sorted(
                        stats.session_create_statuses.items(),
                        key=lambda item: item[0],
                    )
                ),
                "window_session_create_statuses": dict(
                    sorted(
                        stats.window_session_create_statuses.items(),
                        key=lambda item: item[0],
                    )
                ),
                "tail_session_create_statuses": dict(
                    sorted(
                        stats.tail_session_create_statuses.items(),
                        key=lambda item: item[0],
                    )
                ),
                "statuses": dict(
                    sorted(stats.statuses.items(), key=lambda item: item[0])
                ),
                "window_statuses": dict(
                    sorted(stats.window_statuses.items(), key=lambda item: item[0])
                ),
                "tail_statuses": dict(
                    sorted(stats.tail_statuses.items(), key=lambda item: item[0])
                ),
                "other": dict(sorted(stats.errors.items(), key=lambda item: item[0])),
                "window_other": dict(
                    sorted(stats.window_errors.items(), key=lambda item: item[0])
                ),
                "tail_other": dict(
                    sorted(stats.tail_errors.items(), key=lambda item: item[0])
                ),
                "timeouts": stats.timeouts,
                "window_timeouts": stats.window_errors.get("timeout", 0),
                "tail_timeouts": stats.tail_errors.get("timeout", 0),
                "network_errors": stats.errors.get("network_error", 0),
                "window_network_errors": stats.window_errors.get("network_error", 0),
                "tail_network_errors": stats.tail_errors.get("network_error", 0),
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
                    "run": result["run"],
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
