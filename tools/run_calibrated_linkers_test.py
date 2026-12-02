"""Отложенный test Gemma/правил с заранее замороженными порогами."""

import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from dataclasses import replace
import importlib.util
import hashlib
import json
from pathlib import Path
import shutil
import sys
import threading
import time
from urllib.error import HTTPError

from evaluate_accumulation_benchmark import (
    aggregate,
    alert_reason,
    read,
    sha,
    STRATEGIES,
)

ROOT = Path(__file__).resolve().parents[1]


def execute(args):
    runtime, package, output = (
        args.runtime.resolve(),
        args.package.resolve(),
        args.output.resolve(),
    )
    if not output.is_relative_to(ROOT / "data"):
        raise ValueError("Output must be under root data/")
    sys.path[:0] = [str(runtime / "src"), str(runtime / "tools"), str(runtime)]
    from session_pii.components import EmptyDetector
    from session_pii.models import Message, Verdict
    from session_pii.pipeline import Pipeline
    from session_pii.risk import RiskEvaluator, RiskPolicy
    from session_pii.gemma_linker import (
        GemmaLinker,
        GemmaSettings,
        ChatCompletion,
        PROMPT,
    )
    from run_linker_benchmark import FrozenDetector, write
    from ownership import owner_ids
    from evaluate_gemma_linker import load_key, matched_linker_metrics
    from calibrate_cached_risk import measured

    selection = read(args.calibration / "selection.json")
    if (
        selection["test_used"]
        or selection["split"] != "validation"
        or not selection["thresholds_only"]
    ):
        raise ValueError("Expected frozen validation-only thresholds")
    if sha(args.rules_file) != selection["source_comparison_identity"]["rules_sha256"]:
        raise ValueError("Rules changed after calibration")
    manifest = read(package / "manifest.json")
    for name, expected in manifest["files"].items():
        if sha(package / name) != expected:
            raise ValueError("Package checksum mismatch")
    source = read(package / "test/targets/snapshot.json")
    records = source["records"]
    if any(r["split"] != "test" for r in records) or set(selection["session_ids"]) & {
        r["session_id"] for r in records
    }:
        raise ValueError("Calibration/test overlap")
    canonical = args.dataset.resolve() / "test/gold.json"
    if {r["session_id"]: r["gold"] for r in records} != {
        r["session_id"]: r for r in read(canonical)
    }:
        raise ValueError("Test differs from published dataset")
    ner = {
        r["session_id"]: r
        for r in (
            json.loads(line)
            for line in (package / "test/inputs/ner.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        )
    }
    load_key(args.env_file)
    settings = GemmaSettings.from_env(runtime / "configs/linker-gemma-baseline.json")
    policies = {
        m: RiskPolicy.model_validate(row["policy"])
        for m, row in selection["methods"].items()
    }
    identity = dict(
        dataset=manifest["dataset_version"],
        split="test",
        calibration_sha256=sha(args.calibration / "selection.json"),
        package_sha256=sha(package / "manifest.json"),
        published_test_gold_sha256=sha(canonical),
        policies={m: p.model_dump() for m, p in policies.items()},
        rules_sha256=sha(args.rules_file),
        script_sha256=sha(Path(__file__)),
        prompt_sha256=hashlib.sha256(PROMPT.encode()).hexdigest(),
        config_sha256=sha(runtime / "configs/linker-gemma-baseline.json"),
        runtime_sha256={
            name: sha(runtime / name)
            for name in (
                "src/session_pii/risk.py",
                "src/session_pii/pipeline.py",
                "src/session_pii/gemma_linker.py",
                "src/session_pii/normalization.py",
            )
        },
        workers=args.workers,
        model=settings.model,
        context_messages=settings.context_messages,
    )
    if output.exists():
        if not args.resume or read(output / "identity.json") != identity:
            raise ValueError("Existing output requires resume with identical settings")
    else:
        output.mkdir(parents=True)
        if args.warm_start:
            parent = args.warm_start.resolve()
            previous_identity = read(parent / "identity.json")
            for key in identity:
                if (
                    key not in ("workers", "script_sha256")
                    and previous_identity.get(key) != identity[key]
                ):
                    raise ValueError("Warm-start semantic settings changed: " + key)
            write(
                output / "warm-start.json",
                dict(
                    parent_identity_sha256=sha(parent / "identity.json"),
                    previous_workers=previous_identity["workers"],
                    workers=args.workers,
                    reason="Continue identical requests and fixed thresholds with increased concurrency",
                ),
            )
            for name in ("cached_gemma", "context_rules", "gemma-response-cache"):
                if (parent / name).exists():
                    shutil.copytree(parent / name, output / name)
        write(output / "identity.json", identity)
        write(output / "input-snapshot.json", source)
        shutil.copyfile(
            args.calibration / "selection.json",
            output / "frozen-validation-selection.json",
        )
        shutil.copyfile(Path(__file__), output / "test-script.py")
    spec = importlib.util.spec_from_file_location(
        "fixed_andrey_rules", args.rules_file.resolve()
    )
    rules = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rules)
    stop = threading.Event()
    key_locks, key_guard = {}, threading.Lock()

    def run_session(method, row):
        sid = row["session_id"]
        target = output / method / "predictions" / (sid + ".json")
        failure = output / method / "failures" / (sid + ".json")
        if target.exists():
            return "cached"
        if failure.exists() and not args.retry_failures:
            return "previous_failure"
        if stop.is_set():
            return "unattempted"
        calls = []
        remote = ChatCompletion(settings)

        def complete(body):
            if method == "context_rules":
                request = json.loads(body["messages"][-1]["content"])
                started = time.perf_counter()
                response = dict(
                    choices=[
                        dict(
                            finish_reason="stop",
                            message=dict(
                                content=json.dumps(rules.context_rules(request))
                            ),
                        )
                    ]
                )
                calls.append(
                    dict(seconds=time.perf_counter() - started, cache_hit=False)
                )
                return response
            key = hashlib.sha256(
                json.dumps(body, sort_keys=True, ensure_ascii=False).encode()
            ).hexdigest()
            cache = output / "gemma-response-cache" / (key + ".json")
            with key_guard:
                lock = key_locks.setdefault(key, threading.Lock())
            with lock:
                if cache.exists():
                    cached = read(cache)
                    if cached["request"] != body:
                        raise ValueError("Response cache mismatch")
                    response = cached["response"]
                    calls.append(dict(seconds=0.0, cache_hit=True, request_sha256=key))
                    return response
                if stop.is_set():
                    raise RuntimeError("Run stopped after provider error")
                started = time.perf_counter()
                try:
                    response = remote(body)
                finally:
                    elapsed = time.perf_counter() - started
                write(cache, dict(request=body, response=response, seconds=elapsed))
                calls.append(dict(seconds=elapsed, cache_hit=False, request_sha256=key))
                return response

        linker = GemmaLinker(
            replace(settings, api_key="offline-unused")
            if method == "context_rules"
            else settings,
            complete=complete,
        )
        evaluator = RiskEvaluator(policies[method])
        pipe = Pipeline(FrozenDetector(ner[sid]), EmptyDetector(), linker, evaluator)
        facts, verdict, history = (), Verdict(), ()
        first = dict.fromkeys(STRATEGIES)
        entities = []
        index = 0
        try:
            for index, message in enumerate(row["gold"]["messages"], 1):
                msg = Message(message_id=index, text=message["text"])
                step = pipe.process(
                    msg, facts, verdict, session_id=sid, previous_messages=history
                )
                if not step.verdict.coverage_complete:
                    raise ValueError(
                        "Incomplete pipeline: "
                        + ",".join(step.verdict.incomplete_reasons)
                    )
                current = dict(
                    message_only=alert_reason(
                        step.facts[len(facts) :], evaluator, owner_ids
                    ),
                    pooled_known_owners=alert_reason(
                        step.facts, evaluator, owner_ids, pooled=True
                    ),
                    per_person=alert_reason(step.facts, evaluator, owner_ids),
                )
                for strategy, reason in current.items():
                    if reason and first[strategy] is None:
                        first[strategy] = index
                if first["per_person"] != step.verdict.first_alert_message_id:
                    raise ValueError("Replay/Pipeline mismatch")
                entities.extend(
                    dict(
                        message_id=message["id"],
                        start=e.start,
                        end=e.end,
                        type=e.type,
                        person_id=e.person_id,
                        service_contact=e.service_contact,
                    )
                    for e in step.entities
                )
                facts, verdict = step.facts, step.verdict
                history = (history + (msg,))[-settings.context_messages :]
            write(
                target,
                dict(
                    session_id=sid,
                    status="complete",
                    expected=row["expected_first_alert"],
                    uncertain=row["final_uncertain"],
                    people_count=row["people_count"],
                    length_group=row["length_group"],
                    predictions=first,
                    first_alert=first["per_person"],
                    entities=entities,
                    calls=calls,
                ),
            )
            return "complete"
        except Exception as error:
            code = error.code if isinstance(error, HTTPError) else None
            if code in (401, 402, 403, 429):
                stop.set()
            description = (
                f"HTTP {code}"
                if code
                else str(error)[:250]
                if isinstance(error, ValueError)
                else type(error).__name__
            )
            write(
                failure,
                dict(
                    session_id=sid,
                    status="failed",
                    error_type=type(error).__name__,
                    error=description,
                    http_status=code,
                    message_index=index,
                    calls=calls,
                ),
            )
            return "failed"

    def status(stage):
        result = dict(stage=stage, provider_stop=stop.is_set(), methods={})
        for method in policies:
            complete_ids = {
                p.stem for p in (output / method / "predictions").glob("*.json")
            }
            completed = len(complete_ids)
            failed = sum(
                p.stem not in complete_ids
                for p in (output / method / "failures").glob("*.json")
            )
            result["methods"][method] = dict(
                total=len(records), completed=completed, failed=failed
            )
        write(output / "status.json", result)
        print(json.dumps(result), flush=True)

    for method in ("context_rules", "cached_gemma"):
        with ThreadPoolExecutor(
            max_workers=args.workers if method == "cached_gemma" else 1
        ) as pool:
            pending = {pool.submit(run_session, method, row) for row in records}
            while pending:
                finished, pending = wait(
                    pending, timeout=20, return_when=FIRST_COMPLETED
                )
                for future in finished:
                    future.result()
                if not pending or not finished or len(pending) % 25 == 0:
                    status(method)
    common = set.intersection(
        *(
            {p.stem for p in (output / m / "predictions").glob("*.json")}
            for m in policies
        )
    )
    gold = {r["session_id"]: r["gold"] for r in records}
    report = dict(identity=identity, common_completed=len(common), methods={})
    for method in policies:
        predictions = [
            read(p) for p in sorted((output / method / "predictions").glob("*.json"))
        ]
        selected = [r for r in predictions if r["session_id"] in common]
        report["methods"][method] = dict(
            total=len(records),
            completed=len(predictions),
            failed=sum(
                p.stem not in {r["session_id"] for r in predictions}
                for p in (output / method / "failures").glob("*.json")
            ),
            all_completed=aggregate(predictions, measured),
            common=aggregate(selected, measured),
            linker_common=matched_linker_metrics(
                [gold[r["session_id"]] for r in selected], selected
            )
            if selected
            else None,
        )
    write(output / "summary.json", report)
    status("provider_stopped" if stop.is_set() else "complete")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "runtime",
        "package",
        "dataset",
        "rules-file",
        "calibration",
        "output",
        "env-file",
    ):
        parser.add_argument(
            "--" + name,
            type=Path,
            required=name != "env-file",
            default=Path(".env") if name == "env-file" else None,
        )
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--retry-failures", action="store_true")
    parser.add_argument(
        "--warm-start",
        type=Path,
        help="Import an interrupted run with identical semantic settings",
    )
    args = parser.parse_args()
    if not 1 <= args.workers <= 4:
        parser.error("workers must be between 1 and 4")
    execute(args)


if __name__ == "__main__":
    main()
