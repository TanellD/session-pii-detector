"""Сопоставить сохранённую Gemma и правила на одинаковых кандидатах, без API."""

import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import sys

from evaluate_accumulation_benchmark import (
    aggregate,
    alert_reason,
    read,
    sha,
    write,
    STRATEGIES,
)

ROOT = Path(__file__).resolve().parents[1]


def run(args):
    runtime, run, output = (
        args.runtime.resolve(),
        args.gemma_run.resolve(),
        args.output.resolve(),
    )
    if output.exists() or not output.is_relative_to(ROOT / "data"):
        raise ValueError("Use a new output under root data/")
    identity = read(run / "identity.json")
    guard = read(run / "dependency-guard.json")
    for name in (
        "src/session_pii/risk.py",
        "src/session_pii/pipeline.py",
        "src/session_pii/gemma_linker.py",
        "src/session_pii/normalization.py",
    ):
        if sha(runtime / name) != (identity["code"] | guard)[name]:
            raise ValueError("Runtime differs from saved Gemma run: " + name)
    source = read(run / "input-snapshot.json")
    if any(r["split"] != "validation" for r in source["records"]):
        raise ValueError("Expected cached validation run")
    canonical = args.dataset.resolve() / "validation/gold.json"
    if {r["session_id"]: r["gold"] for r in source["records"]} != {
        r["session_id"]: r for r in read(canonical)
    }:
        raise ValueError("Gold differs from published common validation")
    sys.path[:0] = [str(runtime / "src"), str(runtime / "tools"), str(runtime)]
    from session_pii.components import DetectionResult, EmptyDetector, LinkResult
    from session_pii.gemma_linker import GemmaLinker, GemmaSettings
    from session_pii.models import Message, Span, Verdict
    from session_pii.pipeline import Pipeline
    from session_pii.risk import RiskEvaluator, RiskPolicy
    from ownership import owner_ids
    from calibrate_cached_risk import measured
    from evaluate_gemma_linker import matched_linker_metrics

    spec = importlib.util.spec_from_file_location(
        "reviewed_rules", args.rules_file.resolve()
    )
    rules = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rules)
    saved_baseline = RiskPolicy.model_validate(read(run / "baseline-policy.json"))
    baseline = (
        RiskPolicy.model_validate(read(args.policy)) if args.policy else saved_baseline
    )
    evaluator = RiskEvaluator(baseline)
    saved_evaluator = RiskEvaluator(saved_baseline)
    saved, excluded = {}, []
    for row in source["records"]:
        sid = row["session_id"]
        path = run / "predictions" / (sid + ".json")
        if path.exists():
            prediction = read(path)
            if prediction["status"] != "complete" or prediction["session_id"] != sid:
                raise ValueError("Incomplete cached prediction")
            saved[sid] = prediction
        else:
            failure = run / "failures" / (sid + ".json")
            if not failure.exists():
                raise ValueError("Missing prediction without failure record: " + sid)
            excluded.append(dict(session_id=sid, failure_sha256=sha(failure)))
    output.mkdir(parents=True)
    write(output / "input-snapshot.json", source)
    write(output / "policy.json", baseline.model_dump())
    shutil.copyfile(Path(__file__), output / "experiment-script.py")
    shutil.copyfile(
        ROOT / "tools/evaluate_accumulation_benchmark.py",
        output / "aggregation-helper.py",
    )
    shutil.copyfile(args.rules_file, output / "rules-source.py")
    provenance = dict(
        dataset=source["version"],
        split="validation",
        total=len(source["records"]),
        selected=len(saved),
        excluded_gemma_failures=excluded,
        model="Gemma-4-31B-IT",
        candidate_scope="exact same saved post-normalization spans from completed Gemma sessions",
        policy=baseline.model_dump(),
        thresholds_fitted=False,
        new_model_calls=0,
        policy_source_sha256=sha(args.policy or run / "baseline-policy.json"),
        policy_scope="previously calibrated on this validation for Gemma"
        if args.policy
        else "original shared baseline",
        source_identity=identity,
        source_dependency_guard=guard,
        published_gold_sha256=sha(canonical),
        input_snapshot_sha256=sha(run / "input-snapshot.json"),
        prediction_sha256={
            sid: sha(run / "predictions" / (sid + ".json")) for sid in saved
        },
        rules_sha256=sha(args.rules_file),
        script_sha256=sha(Path(__file__)),
        helper_sha256=sha(ROOT / "tools/evaluate_accumulation_benchmark.py"),
        context_messages=3,
    )
    write(output / "identity.json", provenance)

    class Candidates:
        def __init__(self, doc, prediction):
            self.doc, self.prediction = doc, prediction

        def entities(self, message):
            mid = self.doc["messages"][message.message_id - 1]["id"]
            return [e for e in self.prediction["entities"] if e["message_id"] == mid]

        def detect(self, message):
            if message.text != self.doc["messages"][message.message_id - 1]["text"]:
                raise ValueError("Cached text mismatch")
            return DetectionResult(
                tuple(
                    Span(type=e["type"], start=e["start"], end=e["end"])
                    for e in self.entities(message)
                )
            )

    class SavedAssignments:
        def __init__(self, detector):
            self.detector = detector

        def link(self, message, candidates, facts):
            lookup = {
                (e["start"], e["end"], e["type"]): e
                for e in self.detector.entities(message)
            }
            entities = [lookup[(c.start, c.end, c.type)] for c in candidates]
            return LinkResult(
                tuple(
                    tuple(e["person_id"])
                    if isinstance(e["person_id"], list)
                    else e["person_id"]
                    for e in entities
                ),
                service_contacts=tuple(
                    e.get("service_contact", False) for e in entities
                ),
            )

    def rules_linker():
        def complete(body):
            request = json.loads(body["messages"][-1]["content"])
            return dict(
                choices=[
                    dict(
                        finish_reason="stop",
                        message=dict(content=json.dumps(rules.context_rules(request))),
                    )
                ]
            )

        return GemmaLinker(
            GemmaSettings(
                api_key="offline-unused",
                base_url="http://localhost",
                context_messages=3,
            ),
            complete=complete,
        )

    methods = {}
    for method in ("cached_gemma", "context_rules"):
        results = []
        for number, row in enumerate(source["records"], 1):
            sid, doc = row["session_id"], row["gold"]
            if sid not in saved:
                continue
            detector = Candidates(doc, saved[sid])
            linker = (
                SavedAssignments(detector)
                if method == "cached_gemma"
                else rules_linker()
            )
            pipeline = Pipeline(detector, EmptyDetector(), linker, evaluator)
            facts, verdict, history = (), Verdict(), ()
            first = dict.fromkeys(STRATEGIES)
            saved_first = None
            entities, error = [], None
            try:
                for index, message in enumerate(doc["messages"], 1):
                    msg = Message(message_id=index, text=message["text"])
                    step = pipeline.process(
                        msg, facts, verdict, session_id=sid, previous_messages=history
                    )
                    if not step.verdict.coverage_complete:
                        raise ValueError("Incomplete cached pipeline")
                    actual_spans = {(e.start, e.end, e.type) for e in step.entities}
                    expected_spans = {
                        (e["start"], e["end"], e["type"])
                        for e in detector.entities(msg)
                    }
                    if actual_spans != expected_spans or len(step.entities) != len(
                        expected_spans
                    ):
                        raise ValueError("Candidate set changed during replay")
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
                        raise ValueError("Risk replay differs from Pipeline")
                    if saved_first is None and alert_reason(
                        step.facts, saved_evaluator, owner_ids
                    ):
                        saved_first = index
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
                    history = (history + (msg,))[-3:]
                if (
                    method == "cached_gemma"
                    and saved_first != saved[sid]["first_alert"]
                ):
                    raise ValueError("Replay differs from saved Gemma first_alert")
            except (ValueError, KeyError, TypeError) as exc:
                error = str(exc)
            results.append(
                dict(
                    session_id=sid,
                    expected=row["expected_first_alert"],
                    uncertain=row["final_uncertain"],
                    people_count=row["people_count"],
                    length_group=row["length_group"],
                    scenario=row["mode"],
                    status="failed" if error else "complete",
                    error=error,
                    predictions=first,
                    entities=entities,
                )
            )
        write(output / (method + "-predictions.json"), results)
        methods[method] = results
        print(
            method,
            "completed",
            sum(r["status"] == "complete" for r in results),
            "/",
            len(results),
            flush=True,
        )
    common = set.intersection(
        *(
            {r["session_id"] for r in rows if r["status"] == "complete"}
            for rows in methods.values()
        )
    )
    gold = {r["session_id"]: r["gold"] for r in source["records"]}
    reports = {}
    for method, rows in methods.items():
        comparable = [r for r in rows if r["session_id"] in common]
        metrics = aggregate(comparable, measured)
        metrics["all_selected"] = len(rows)
        metrics["failures"] = [
            dict(session_id=r["session_id"], error=r["error"])
            for r in rows
            if r["status"] != "complete"
        ]
        metrics["linker"] = matched_linker_metrics(
            [gold[r["session_id"]] for r in comparable], comparable
        )
        metrics["by_people"] = {
            str(k): aggregate(
                [r for r in comparable if r["people_count"] == k], measured
            )
            for k in range(4)
        }
        reports[method] = metrics
    write(
        output / "summary.json",
        dict(identity=provenance, common_completed=len(common), methods=reports),
    )
    return output


def report(output):
    summary = read(output / "summary.json")
    print("Common sessions:", summary["common_completed"])
    for method, row in summary["methods"].items():
        print(method, "linker", json.dumps(row["linker"]))
        for strategy, metric in row["strategies"].items():
            print(
                strategy,
                json.dumps(
                    {
                        k: metric[k]
                        for k in (
                            "timely",
                            "session",
                            "fp0",
                            "fp0_denominator",
                            "fp_negative_all_numerator",
                            "fp_negative_all_denominator",
                            "offset_summary",
                        )
                    }
                ),
            )
        print("Paired:", json.dumps(row["comparison_counts"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("runtime", "gemma-run", "dataset", "rules-file"):
        parser.add_argument("--" + name, type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report-only", action="store_true")
    parser.add_argument(
        "--policy", type=Path, help="Frozen existing risk policy; no fitting"
    )
    args = parser.parse_args()
    if not args.report_only and any(
        v is None for v in (args.runtime, args.gemma_run, args.dataset, args.rules_file)
    ):
        parser.error("runtime, gemma-run, dataset and rules-file required")
    report(args.output if args.report_only else run(args))


if __name__ == "__main__":
    main()
