"""Сравнение накопления на общем benchmark; без инференса и подбора порогов."""

import argparse
from collections import defaultdict
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import shutil
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
STRATEGIES = ("message_only", "pooled_known_owners", "per_person")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def alert_reason(facts, evaluator, owner_ids, pooled=False):
    people, unknown = defaultdict(list), []
    for fact in facts:
        owners = owner_ids(fact.person_id)
        if not owners:
            unknown.append(fact)
        else:
            for owner in ("pooled",) if pooled else owners:
                people[owner].append(fact)
    assessments = [evaluator.assess(tuple(rows)) for rows in people.values()]
    assessments.append(evaluator.assess(tuple(unknown), unknown=True))
    rules = {rule for assessment in assessments for rule in assessment.rules}
    return next(
        (
            rule
            for rule in ("red_rule", "combination_rule", "score_rule")
            if rule in rules
        ),
        None,
    )


def aggregate(rows, measured):
    successful = [r for r in rows if r["status"] == "complete"]
    result = dict(
        total=len(rows),
        completed=len(successful),
        failed=len(rows) - len(successful),
        strategies={},
    )
    expected = [
        dict(expected=r["expected"], uncertain=r["uncertain"]) for r in successful
    ]
    for strategy in STRATEGIES:
        result["strategies"][strategy] = (
            measured(expected, [r["predictions"][strategy] for r in successful])
            if successful
            else None
        )
        value = result["strategies"][strategy]
        if value is not None:
            value["fp_negative_all_numerator"] = value["session"]["fp"]
            value["fp_negative_all_denominator"] = sum(
                r["expected"] is None for r in successful
            )
            value["fp0_numerator"] = sum(
                r["expected"] is None
                and not r["uncertain"]
                and r["predictions"][strategy] is not None
                for r in successful
            )
            offsets = value["offsets"]
            absolute = sorted(abs(v) for v in offsets)
            value["offset_summary"] = dict(
                n=len(offsets),
                early=sum(v < 0 for v in offsets),
                exact=sum(v == 0 for v in offsets),
                late=sum(v > 0 for v in offsets),
                median_abs=statistics.median(absolute) if absolute else None,
                p95_abs=absolute[math.ceil(0.95 * len(absolute)) - 1]
                if absolute
                else None,
                max_abs=max(absolute) if absolute else None,
                quantile_method="nearest_rank",
            )
    for alternative in STRATEGIES[:-1]:
        pairs = []
        for row in successful:
            gold = row["expected"]
            per = row["predictions"]["per_person"]
            other = row["predictions"][alternative]
            if per != other:
                pairs.append(
                    dict(
                        session_id=row["session_id"],
                        expected=gold,
                        per_person=per,
                        alternative=other,
                        per_person_exact=gold is not None and per == gold,
                        alternative_exact=gold is not None and other == gold,
                        per_person_false_negative_session=gold is not None
                        and per is None,
                        alternative_false_negative_session=gold is not None
                        and other is None,
                        per_person_false_positive_session=gold is None
                        and per is not None,
                        alternative_false_positive_session=gold is None
                        and other is not None,
                    )
                )
        result.setdefault("differences", {})[alternative] = pairs
        result.setdefault("comparison_counts", {})[alternative] = dict(
            changed=len(pairs),
            exact_gained=sum(
                r["per_person_exact"] and not r["alternative_exact"] for r in pairs
            ),
            exact_lost=sum(
                r["alternative_exact"] and not r["per_person_exact"] for r in pairs
            ),
            negative_alerts_avoided=sum(
                r["alternative_false_positive_session"]
                and not r["per_person_false_positive_session"]
                for r in pairs
            ),
            negative_alerts_added=sum(
                r["per_person_false_positive_session"]
                and not r["alternative_false_positive_session"]
                for r in pairs
            ),
        )
    return result


def run(args):
    runtime, package, output = (
        args.runtime.resolve(),
        args.package.resolve(),
        args.output.resolve(),
    )
    if not output.is_relative_to(ROOT / "data") or output.exists():
        raise ValueError("Use a new output under root data/")
    manifest = read(package / "manifest.json")
    if manifest["dataset_version"] != "session-benchmark-2400-v5":
        raise ValueError("Expected common frozen v5")
    for name, expected in manifest["files"].items():
        if sha(package / name) != expected:
            raise ValueError("Package checksum mismatch: " + name)
    sys.path[:0] = [str(runtime / "src"), str(runtime / "tools"), str(runtime)]
    from session_pii.components import EmptyDetector, LinkResult
    from session_pii.gemma_linker import GemmaLinker, GemmaSettings
    from session_pii.models import Message, Verdict
    from session_pii.pipeline import Pipeline
    from session_pii.risk import RiskEvaluator, RiskPolicy
    from ownership import owner_ids
    from run_linker_benchmark import FrozenDetector, gold_input
    from calibrate_cached_risk import measured

    spec = importlib.util.spec_from_file_location(
        "reviewed_andrey_rules", args.rules_file.resolve()
    )
    rules = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rules)
    source = read(package / args.split / "targets/snapshot.json")
    records = source["records"]
    if any(r["split"] != args.split for r in records):
        raise ValueError("Mixed input split")
    canonical = args.dataset.resolve() / args.split / "gold.json"
    if {r["session_id"]: r["gold"] for r in records} != {
        r["session_id"]: r for r in read(canonical)
    }:
        raise ValueError("Package gold differs from the published common dataset")
    ner = {
        r["session_id"]: r
        for r in (
            json.loads(line)
            for line in (package / args.split / "inputs/ner.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        )
    }
    inputs = {
        r["session_id"]: r for r in read(package / args.split / "inputs/sessions.json")
    }
    policy = RiskPolicy.model_validate(
        read(args.policy or package / "baseline-policy.json")
    )
    evaluator = RiskEvaluator(policy)
    output.mkdir(parents=True)
    write(output / "policy.json", policy.model_dump())
    write(output / "input-snapshot.json", source)
    shutil.copyfile(Path(__file__), output / "experiment-script.py")
    shutil.copyfile(args.rules_file, output / "rules-source.py")
    runtime_files = (
        "src/session_pii/pipeline.py",
        "src/session_pii/risk.py",
        "src/session_pii/normalization.py",
        "src/session_pii/gemma_linker.py",
        "tools/calibrate_cached_risk.py",
        "tools/evaluate_random_linker.py",
    )
    identity = dict(
        dataset=manifest["dataset_version"],
        package_sha256=sha(package / "manifest.json"),
        split=args.split,
        thresholds_fitted=False,
        context_messages=3,
        published_gold_sha256=sha(canonical),
        policy=policy.model_dump(),
        script_sha256=sha(Path(__file__)),
        rules_sha256=sha(args.rules_file),
        rules_source="PR54@62c9ddbade18d5ff6a94d2af9fcb97a1658a97b5",
        runtime_sha256={name: sha(runtime / name) for name in runtime_files},
        runtime_commit=subprocess.check_output(
            ["git", "-C", str(runtime), "rev-parse", "HEAD"], text=True
        ).strip(),
        metric_scope="completed common sessions per input mode; failures never negative",
        comparison="same linking and risk weights/thresholds; only fact aggregation changes",
    )
    write(output / "identity.json", identity)

    class GoldLinker:
        def __init__(self, record):
            doc = record["gold"]
            self.mids = [m["id"] for m in doc["messages"]]
            self.entities = {
                (e["message_id"], e["start"], e["end"], e["type"]): e
                for e in doc["entities"]
            }
            self.service = set(record["gold_service_contacts"])

        def link(self, message, candidates, facts):
            entities = [
                self.entities[
                    (self.mids[message.message_id - 1], c.start, c.end, c.type)
                ]
                for c in candidates
            ]
            return LinkResult(
                tuple(
                    tuple(e["person_id"])
                    if isinstance(e["person_id"], list)
                    else e["person_id"]
                    for e in entities
                ),
                service_contacts=tuple(e["id"] in self.service for e in entities),
            )

    def make_rules_linker():
        def complete(body):
            request = json.loads(body["messages"][-1]["content"])
            response = rules.context_rules(request)
            return dict(
                choices=[
                    dict(
                        finish_reason="stop", message=dict(content=json.dumps(response))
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

    modes = {}
    for mode in ("gold_spans_gold_owners", "gold_spans_rules", "recorded_ner_rules"):
        results = []
        for number, row in enumerate(records, 1):
            sid, document = row["session_id"], row["gold"]
            detector = FrozenDetector(
                ner[sid] if mode == "recorded_ner_rules" else gold_input(document)
            )
            linker = (
                GoldLinker(row)
                if mode == "gold_spans_gold_owners"
                else make_rules_linker()
            )
            pipe = Pipeline(detector, EmptyDetector(), linker, evaluator)
            facts, verdict, history = (), Verdict(), ()
            first = dict.fromkeys(STRATEGIES)
            reasons = dict.fromkeys(STRATEGIES)
            trace, linked_entities, error = [], [], None
            try:
                for index, message in enumerate(inputs[sid]["messages"], 1):
                    msg = Message(message_id=index, text=message["text"])
                    step = pipe.process(
                        msg, facts, verdict, session_id=sid, previous_messages=history
                    )
                    if not step.verdict.coverage_complete:
                        raise ValueError(
                            "Incomplete pipeline: "
                            + ",".join(step.verdict.incomplete_reasons)
                        )
                    now = dict(
                        message_only=alert_reason(
                            step.facts[len(facts) :], evaluator, owner_ids
                        ),
                        pooled_known_owners=alert_reason(
                            step.facts, evaluator, owner_ids, pooled=True
                        ),
                        per_person=alert_reason(step.facts, evaluator, owner_ids),
                    )
                    if step.verdict.first_alert_message_id != (
                        first["per_person"]
                        if first["per_person"] is not None
                        else index
                        if now["per_person"]
                        else None
                    ):
                        raise ValueError("Per-person replay differs from Pipeline")
                    for strategy, reason in now.items():
                        if reason and first[strategy] is None:
                            first[strategy], reasons[strategy] = index, reason
                    trace.append(
                        dict(
                            message_id=index,
                            current_rules=now,
                            fact_count=len(step.facts),
                            person_scores={
                                p: r.risk_score
                                for p, r in step.verdict.person_risks.items()
                            },
                            unknown_score=step.verdict.unknown_risk.risk_score,
                        )
                    )
                    linked_entities.extend(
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
            except (ValueError, KeyError, TypeError) as exc:
                error = str(exc)
            results.append(
                dict(
                    session_id=sid,
                    people_count=row["people_count"],
                    length_group=row["length_group"],
                    family=row["family"],
                    scenario=row["mode"],
                    uncertain=row["final_uncertain"],
                    negative_controls=row["negative_controls"],
                    expected=row["expected_first_alert"],
                    status="failed" if error else "complete",
                    error=error,
                    predictions=first,
                    reasons=reasons,
                    trace=trace,
                    entities=linked_entities,
                )
            )
            if number % 120 == 0:
                print(f"{mode}: {number}/{len(records)}", flush=True)
        write(output / (mode + "-predictions.json"), results)
        metrics = aggregate(results, measured)
        metrics["by_people"] = {
            str(k): aggregate([r for r in results if r["people_count"] == k], measured)
            for k in range(4)
        }
        metrics["by_scenario"] = {
            k: aggregate([r for r in results if r["scenario"] == k], measured)
            for k in sorted({r["scenario"] for r in results})
        }
        metrics["by_length"] = {
            k: aggregate([r for r in results if r["length_group"] == k], measured)
            for k in ("short", "long")
        }
        metrics["failures"] = [
            dict(session_id=r["session_id"], error=r["error"])
            for r in results
            if r["status"] != "complete"
        ]
        metrics["missed_per_person"] = [
            dict(
                session_id=r["session_id"],
                scenario=r["scenario"],
                expected=r["expected"],
                final_max_person_score=max(
                    (
                        v
                        for v in r["trace"][-1]["person_scores"].values()
                        if v is not None
                    ),
                    default=None,
                ),
            )
            for r in results
            if r["status"] == "complete"
            and r["expected"] is not None
            and r["predictions"]["per_person"] is None
        ]
        from evaluate_gemma_linker import matched_linker_metrics

        completed = [r for r in results if r["status"] == "complete"]
        gold_by_id = {r["session_id"]: r["gold"] for r in records}
        metrics["linker_on_matched_spans"] = matched_linker_metrics(
            [gold_by_id[r["session_id"]] for r in completed], completed
        )
        modes[mode] = metrics
    # Дополнительное сопоставление ideal и real-ner на одном успешном наборе.
    common_ids = {
        r["session_id"]
        for r in read(output / "recorded_ner_rules-predictions.json")
        if r["status"] == "complete"
    }
    common = {
        mode: aggregate(
            [
                r
                for r in read(output / (mode + "-predictions.json"))
                if r["session_id"] in common_ids
            ],
            measured,
        )
        for mode in modes
    }
    write(
        output / "summary.json",
        dict(identity=identity, modes=modes, common_real_ner_sessions=common),
    )
    return output


def report(output):
    summary = read(output / "summary.json")
    print(
        "Mode | strategy | completed | TP FP FN (timely) | F2-timely | F2-session | FP0",
        flush=True,
    )
    for mode, metrics in summary["modes"].items():
        for strategy, value in metrics["strategies"].items():
            compact = dict(
                timely=value["timely"],
                session=value["session"],
                fp0=value["fp0"],
                fp0_denominator=value["fp0_denominator"],
                fp_negative_all=value["fp_negative_all"],
                negative_all_counts=[
                    value["fp_negative_all_numerator"],
                    value["fp_negative_all_denominator"],
                ],
                offsets=value["offset_summary"],
            )
            print(
                mode,
                strategy,
                metrics["completed"],
                json.dumps(compact, ensure_ascii=False),
                sep=" | ",
            )
        print(
            "Pairwise:",
            json.dumps(metrics["linker_on_matched_spans"], ensure_ascii=False),
        )
        print(
            "Paired differences:",
            json.dumps(metrics["comparison_counts"], ensure_ascii=False),
        )
        if mode == "gold_spans_gold_owners":
            print(
                "Gold misses:",
                json.dumps(metrics["missed_per_person"], ensure_ascii=False),
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--package", type=Path)
    parser.add_argument("--rules-file", type=Path)
    parser.add_argument(
        "--dataset",
        type=Path,
        help="Published release original/ or frozen dataset root",
    )
    parser.add_argument(
        "--split", choices=("train", "validation", "test"), default="test"
    )
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args()
    if not args.report_only and any(
        v is None for v in (args.runtime, args.package, args.rules_file, args.dataset)
    ):
        parser.error(
            "runtime, package, rules-file and dataset are required for a new run"
        )
    output = args.output if args.report_only else run(args)
    report(output)


if __name__ == "__main__":
    main()
