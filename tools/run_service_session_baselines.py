"""Сравнить способы накопления на одном прогоне сервисного пайплайна."""

# ruff: noqa: E402

import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from cheap_linker_baselines import context_rules
from evaluate_random_linker import ReferenceDetector, ReferenceLinker, record_detector
from evaluate_session_alerts import evaluate
from ownership import owner_ids
from prepare_session_corpus import digest, write_json
from run_session_baselines import STRATEGIES, code_version, load_corpus
from session_pii.components import EmptyDetector
from session_pii.detectors import DetectorSettings
from session_pii.gemma_linker import GemmaLinker, GemmaSettings
from session_pii.models import Message, Verdict
from session_pii.pipeline import Pipeline
from session_pii.risk import RiskEvaluator, RiskPolicy


RULE_ORDER = ("red_rule", "combination_rule", "score_rule")


def alert_reason(facts, evaluator, *, pooled=False):
    people, unknown = defaultdict(list), []
    for fact in facts:
        owners = owner_ids(fact.person_id)
        if not owners:
            unknown.append(fact)
        else:
            for owner in (("pooled",) if pooled else owners):
                people[owner].append(fact)
    risks = [evaluator.assess(tuple(rows)) for rows in people.values()]
    risks.append(evaluator.assess(tuple(unknown), unknown=True))
    rules = {rule for risk in risks for rule in risk.rules}
    return next((rule for rule in RULE_ORDER if rule in rules), None)


def replay(document, detector, linker, evaluator):
    sid = document["session_id"]
    pipe = Pipeline(detector, EmptyDetector(), linker, evaluator)
    verdict, facts, history = Verdict(), (), ()
    first = {}
    for index, row in enumerate(document["messages"], 1):
        message = Message(message_id=index, text=row["text"])
        try:
            step = pipe.process(
                message, facts, verdict, session_id=sid, previous_messages=history
            )
        except ValueError as exc:
            error = str(exc)
            break
        if not step.verdict.coverage_complete:
            error = ", ".join(step.verdict.incomplete_reasons)
            break
        reasons = {
            "message_only": alert_reason(step.facts[len(facts) :], evaluator),
            "pooled_known_owners": alert_reason(step.facts, evaluator, pooled=True),
        }
        for strategy, reason in reasons.items():
            if reason:
                first.setdefault(strategy, (index, reason))
        facts, verdict = step.facts, step.verdict
        history = (history + (message,))[-3:]
    else:
        error = None
    first["per_person"] = (verdict.first_alert_message_id, verdict.first_alert_reason)
    return {
        strategy: dict(
            session_id=sid,
            status="error" if error else "complete",
            t_pred=first.get(strategy, (None, None))[0],
            rule_id=first.get(strategy, (None, None))[1],
            error=error,
        )
        for strategy in STRATEGIES
    }


def local_linker():
    def complete(body):
        request = json.loads(body["messages"][-1]["content"])
        content = json.dumps(context_rules(request))
        return {"choices": [{"finish_reason": "stop", "message": {"content": content}}]}

    return GemmaLinker(
        GemmaSettings(api_key="offline-unused", base_url="http://localhost", context_messages=3),
        complete=complete,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a fresh output directory")
    documents, manifest, gold = load_corpus(args.corpus)
    policy_path = ROOT / "configs/runtime-risk-policy.json"
    policy = RiskPolicy.model_validate_json(policy_path.read_text(encoding="utf-8"))
    evaluator = RiskEvaluator(policy)
    groups = {r["session_id"]: r["split"] for r in manifest["sessions"]}
    families = {r["session_id"]: r["family"] for r in manifest["sessions"]}
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    args.output.mkdir(parents=True, exist_ok=False)
    settings = DetectorSettings(
        mode="gliner", model_dir=args.model_dir, adapter_revision="v2"
    )
    detector, _ = record_detector(documents, settings, args.output)
    modes = {}
    for name in ("gold_spans_and_owners", "regex_gliner_v2"):
        variants = {strategy: [] for strategy in STRATEGIES}
        for doc in documents:
            if name == "gold_spans_and_owners":
                result = replay(
                    doc,
                    ReferenceDetector(doc),
                    ReferenceLinker(doc, families[doc["session_id"]]),
                    evaluator,
                )
            else:
                result = replay(doc, detector, local_linker(), evaluator)
            for strategy, prediction in result.items():
                variants[strategy].append(prediction)
        modes[name] = variants
    predictions = {
        key: gold[key] for key in ("sessions_sha256", "policy", "policy_sha256")
    }
    if "review_policy" in gold:
        predictions["review_policy"] = gold["review_policy"]
    predictions.update(
        gold_sha256_for_report=digest(args.corpus / "gold.json"),
        session_splits=groups,
        implementation=code_version(),
        runtime_policy=policy.version,
        runtime_policy_sha256=digest(policy_path),
        adapter_revision=settings.adapter_revision,
        detector_config_sha256=digest(settings.config_path),
        model_manifest_sha256=digest(args.model_dir / "manifest.json"),
        linker="context_rules",
        modes=modes,
    )
    write_json(args.output / "predictions.json", predictions)
    write_json(args.output / "metrics.json", evaluate(gold, predictions))
    print(args.output / "metrics.json")


if __name__ == "__main__":
    main()
