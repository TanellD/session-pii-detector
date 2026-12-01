"""Раздельный подбор весов риска и порогов; test читается только в режиме evaluate."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import sys

from evaluate_accumulation_benchmark import read, sha, write

ROOT = Path(__file__).resolve().parents[1]
METHODS = ("cached_gemma", "context_rules")
RED = {"passport", "snils", "individual_inn", "bank_card"}


def runtime_imports(runtime):
    sys.path[:0] = [str(runtime / "src"), str(runtime / "tools"), str(runtime)]
    from session_pii.risk import RiskPolicy
    from tune_runtime_risk import Replay, prepare, replay_actual, objective, policy_from
    from calibrate_cached_risk import measured

    return RiskPolicy, Replay, prepare, replay_actual, objective, policy_from, measured


def prepare_rows(snapshot, predictions, policy, prepare):
    records, features = [], []
    for row in snapshot["records"]:
        if row["session_id"] not in predictions:
            continue
        record = dict(
            row,
            expected=row["expected_first_alert"],
            uncertain=row["final_uncertain"],
            bucket=f"people-{row['people_count']}/{row['length_group']}",
            calculator_assessment=dict(
                messages=[dict(annotation_uncertain=row["final_uncertain"])]
            ),
        )
        records.append(record)
        features.append(prepare(record, predictions[row["session_id"]], policy))
    if len(records) != len(predictions):
        raise ValueError("Predictions outside snapshot")
    return records, features


def search(replay, keys, initial, threshold_grid, seed, trials, objective):
    import numpy as np

    base_weights, base_person, base_unknown = initial
    nonred = [i for i, k in enumerate(keys) if k not in RED]
    active = [i for i in nonred if replay.features[:, i].any()]
    weight_grid = tuple(range(5, 101, 5))
    evaluated = 0
    memo = {}

    def rank(params):
        nonlocal evaluated
        w, p, u = params
        # Одиночный некрасный факт не вызывает score_rule; нулевые веса запрещены.
        if any(w[i] < 5 or w[i] > min(p, u) for i in nonred):
            return (-1.0, -1.0, -(10**9))
        key = (*map(int, w), int(p), int(u))
        if key not in memo:
            evaluated += 1
            distance = (
                int(np.abs(w - base_weights).sum())
                + abs(p - base_person)
                + abs(u - base_unknown)
            )
            memo[key] = (*objective(replay.gold, replay.predict(w, p, u)), -distance)
        return memo[key]

    best = initial
    best_rank = rank(best)
    # Полный перебор порогов при исходных весах входит в общий бюджет обоих методов.
    for p in threshold_grid:
        for u in threshold_grid:
            candidate = base_weights.copy(), p, u
            value = rank(candidate)
            if value > best_rank:
                best, best_rank = candidate, value
    threshold_only = best
    pool = [(best_rank, best), (rank(initial), initial)]
    rng = np.random.default_rng(seed)
    # Разные исходные масштабы; затем уточняются и веса, и оба порога.
    for _ in range(trials):
        weights = base_weights.copy()
        weights[active] = rng.choice(weight_grid, size=len(active))
        floor = int(weights[nonred].max())
        allowed = [v for v in threshold_grid if v >= floor]
        candidate = weights, int(rng.choice(allowed)), int(rng.choice(allowed))
        pool.append((rank(candidate), candidate))
    pool.sort(key=lambda r: r[0], reverse=True)
    starts = []
    seen = set()
    for value, params in pool:
        key = (*map(int, params[0]), int(params[1]), int(params[2]))
        if key not in seen:
            starts.append((value, params))
            seen.add(key)
        if len(starts) == 5:
            break
    for restart, (current_rank, current) in enumerate(starts, 1):
        for _ in range(3):
            improved = False
            for dimension in [*active, len(keys), len(keys) + 1]:
                local, local_rank = current, current_rank
                for value in weight_grid if dimension < len(keys) else threshold_grid:
                    weights, p, u = current[0].copy(), current[1], current[2]
                    if dimension < len(keys):
                        weights[dimension] = value
                    elif dimension == len(keys):
                        p = value
                    else:
                        u = value
                    candidate = weights, p, u
                    value_rank = rank(candidate)
                    if value_rank > local_rank:
                        local, local_rank = candidate, value_rank
                if local_rank > current_rank:
                    current, current_rank = local, local_rank
                    improved = True
            if not improved:
                break
        if current_rank > best_rank:
            best, best_rank = current, current_rank
        print(
            f"restart {restart}/{len(starts)}; evaluated={evaluated}; validation F2={best_rank[0]:.6f}",
            flush=True,
        )
    return best, threshold_only, evaluated


def fit(args):
    import numpy as np

    RiskPolicy, Replay, prepare, replay_actual, objective, policy_from, measured = (
        runtime_imports(args.runtime.resolve())
    )
    source = args.comparison.resolve()
    snapshot = read(source / "input-snapshot.json")
    if any(r["split"] != "validation" for r in snapshot["records"]):
        raise ValueError("Only validation accepted for fitting")
    baseline = RiskPolicy.model_validate(read(source / "policy.json"))
    keys = sorted(baseline.weights)
    initial = (
        np.array([round(baseline.weights[k] * 100) for k in keys]),
        round(baseline.person_threshold * 100),
        round(baseline.unknown_threshold * 100),
    )
    inputs = {}
    common = None
    for method in METHODS:
        rows = read(source / (method + "-predictions.json"))
        if any(p["status"] != "complete" for p in rows):
            raise ValueError("Only completed validation predictions accepted")
        by_id = {
            p["session_id"]: dict(p, first_alert=p["predictions"]["per_person"])
            for p in rows
        }
        if common is not None and common != set(by_id):
            raise ValueError("Different validation IDs")
        common = set(by_id)
        records, features = prepare_rows(snapshot, by_id, baseline, prepare)
        replay = Replay(features, keys)
        if [int(x) or None for x in replay.predict(*initial)] != [
            by_id[r["session_id"]]["first_alert"] for r in records
        ]:
            raise ValueError("Baseline replay mismatch")
        inputs[method] = (records, features, by_id, replay)
    cap = max(
        200,
        *(int(v[3].features.sum(axis=1).max(initial=0)) * 100 for v in inputs.values()),
    )
    threshold_grid = sorted(set(range(5, 201, 5)) | {cap})
    selection = dict(
        split="validation",
        session_ids=sorted(common),
        sessions=len(common),
        test_used=False,
        weights_changed=True,
        thresholds_only=False,
        seed=args.seed,
        trials=args.trials,
        search="full baseline threshold grid; seeded random weights/thresholds; top 5 coordinate restarts, 3 sweeps",
        objective="max F2-timely, tie F2-session, tie min L1 distance to baseline; stable enumeration",
        constraints="non-red weights 0.05..1.00 step 0.05, each <= both thresholds; red fixed; mandatory rules unchanged",
        threshold_grid=[v / 100 for v in threshold_grid],
        weight_grid=[v / 100 for v in range(5, 101, 5)],
        source=str(source.relative_to(ROOT)),
        source_snapshot_sha256=sha(source / "input-snapshot.json"),
        source_comparison_identity=read(source / "summary.json")["identity"],
        script_sha256=sha(Path(__file__)),
        baseline=baseline.model_dump(),
        runtime_sha256={
            p: sha(args.runtime / p)
            for p in (
                "src/session_pii/risk.py",
                "src/session_pii/normalization.py",
                "tools/tune_runtime_risk.py",
            )
        },
        methods={},
    )
    for method, (records, features, by_id, replay) in inputs.items():
        print(method, flush=True)
        best, threshold_only, evaluated = search(
            replay, keys, initial, threshold_grid, args.seed, args.trials, objective
        )
        policy = policy_from(best, baseline, keys, "common-validation-joint-" + method)
        actual = [replay_actual(r, by_id[r["session_id"]], policy) for r in records]
        if actual != [int(x) or None for x in replay.predict(*best)]:
            raise ValueError("Selected policy actual replay mismatch")
        support = {
            k: dict(
                validation_sessions=sum(
                    any(
                        s["features"].get(k, 0) > 0 for step in r["steps"] for s in step
                    )
                    for r in features
                ),
                fixed=(k in RED or not replay.features[:, i].any()),
            )
            for i, k in enumerate(keys)
        }
        selection["methods"][method] = dict(
            policy=policy.model_dump(),
            validation=measured(records, actual),
            first_alerts=dict(zip([r["session_id"] for r in records], actual)),
            support=support,
            evaluated_candidates=evaluated,
            threshold_only_validation=replay.metrics(threshold_only),
            predictions_sha256=sha(source / (method + "-predictions.json")),
        )
        write(args.output / (method + "-policy.json"), policy.model_dump())
    write(args.output / "selection.json", selection)
    shutil.copyfile(Path(__file__), args.output / "calibration-script.py")
    print("Selection frozen: " + str(args.output / "selection.json"), flush=True)


def evaluate(args):
    RiskPolicy, Replay, prepare, replay_actual, objective, policy_from, measured = (
        runtime_imports(args.runtime.resolve())
    )
    selection = read(args.selection / "selection.json")
    snapshot = read(args.test_run / "input-snapshot.json")
    if (
        selection["test_used"]
        or selection["split"] != "validation"
        or any(r["split"] != "test" for r in snapshot["records"])
    ):
        raise ValueError("Wrong split")
    if set(selection["session_ids"]) & {r["session_id"] for r in snapshot["records"]}:
        raise ValueError("Split overlap")
    for path, digest in selection["runtime_sha256"].items():
        if sha(args.runtime / path) != digest:
            raise ValueError("Runtime changed")
    original = read(args.test_run / "summary.json")
    # Сохранённые назначения должны принадлежать тем же версиям линкеров и риска.
    source_identity = selection["source_comparison_identity"]
    checks = dict(
        rules_sha256=source_identity["rules_sha256"],
        config_sha256=source_identity["source_identity"]["linker_config_sha256"],
    )
    for key, value in checks.items():
        if original["identity"][key] != value:
            raise ValueError("Linker configuration mismatch: " + key)
    from session_pii.gemma_linker import PROMPT

    # Старый runner хешировал JSON-строку, новый — UTF-8 текст промпта.
    old_prompt_hash = hashlib.sha256(
        json.dumps(PROMPT, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
    new_prompt_hash = hashlib.sha256(PROMPT.encode()).hexdigest()
    if (
        source_identity["source_identity"]["prompt_sha256"] != old_prompt_hash
        or original["identity"]["prompt_sha256"] != new_prompt_hash
    ):
        raise ValueError("Prompt content changed")
    for key in (
        "src/session_pii/gemma_linker.py",
        "src/session_pii/pipeline.py",
        "src/session_pii/normalization.py",
    ):
        if (
            original["identity"]["runtime_sha256"][key]
            != source_identity["source_identity"]["code"][key]
            or sha(args.runtime / key) != original["identity"]["runtime_sha256"][key]
        ):
            raise ValueError("Linker/runtime changed: " + key)
    predictions = {
        m: {p.stem: read(p) for p in (args.test_run / m / "predictions").glob("*.json")}
        for m in METHODS
    }
    common = set.intersection(*(set(p) for p in predictions.values()))
    report = dict(
        selection_sha256=sha(args.selection / "selection.json"),
        test_source=str(args.test_run),
        test_identity_sha256=sha(args.test_run / "identity.json"),
        test_snapshot_sha256=sha(args.test_run / "input-snapshot.json"),
        common_completed=len(common),
        test_sessions=len(snapshot["records"]),
        validation_sessions=selection["sessions"],
        validation_test_disjoint=True,
        prompt_identity_verified=True,
        prompt_hash_encodings=dict(
            validation="sha256(JSON string, ensure_ascii=False, sort_keys=True)",
            test="sha256(UTF-8 text)",
        ),
        methods={},
    )
    for method in METHODS:
        policy = RiskPolicy.model_validate(selection["methods"][method]["policy"])
        by_id = predictions[method]
        records, features = prepare_rows(snapshot, by_id, policy, prepare)
        keys = sorted(policy.weights)
        import numpy as np

        params = (
            np.array([round(policy.weights[k] * 100) for k in keys]),
            round(policy.person_threshold * 100),
            round(policy.unknown_threshold * 100),
        )
        actual = [replay_actual(r, by_id[r["session_id"]], policy) for r in records]
        if actual != [int(x) or None for x in Replay(features, keys).predict(*params)]:
            raise ValueError("Test replay mismatch")
        results = [
            dict(
                session_id=r["session_id"],
                expected=r["expected_first_alert"],
                uncertain=r["final_uncertain"],
                first_alert=p,
            )
            for r, p in zip(records, actual)
        ]

        def metrics(rows):
            value = measured(rows, [r["first_alert"] for r in rows])
            value["fp0_numerator"] = sum(
                r["expected"] is None
                and not r["uncertain"]
                and r["first_alert"] is not None
                for r in rows
            )
            value["fp_negative_all_denominator"] = sum(
                r["expected"] is None for r in rows
            )
            return value

        failures = [
            read(p)
            for p in (args.test_run / method / "failures").glob("*.json")
            if p.stem not in by_id
        ]
        report["methods"][method] = dict(
            policy=policy.model_dump(),
            validation=selection["methods"][method]["validation"],
            completed=len(records),
            failed=len(failures),
            unattempted=len(snapshot["records"]) - len(records) - len(failures),
            test_common=metrics([r for r in results if r["session_id"] in common]),
            test_all_completed=metrics(results),
            predictions_sha256={
                p.name: sha(p)
                for p in sorted((args.test_run / method / "predictions").glob("*.json"))
            },
            failure_types=dict(Counter(f["error"] for f in failures)),
        )
        write(args.output / (method + "-predictions.json"), results)
    write(args.output / "report.json", report)
    shutil.copyfile(
        args.selection / "selection.json", args.output / "frozen-selection.json"
    )
    shutil.copyfile(Path(__file__), args.output / "evaluation-script.py")
    print("Report: " + str(args.output / "report.json"), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("fit", "evaluate"))
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--comparison", type=Path)
    parser.add_argument("--selection", type=Path)
    parser.add_argument("--test-run", type=Path)
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--trials", type=int, default=1500)
    args = parser.parse_args()
    if args.mode == "fit" and (not args.comparison or args.test_run or args.selection):
        parser.error("fit requires only --comparison")
    if args.mode == "evaluate" and (
        not args.selection or not args.test_run or args.comparison
    ):
        parser.error("evaluate requires --selection and --test-run")
    if args.output.exists() or not args.output.resolve().is_relative_to(ROOT / "data"):
        parser.error("Use new output under data/")
    args.output.mkdir(parents=True)
    (fit if args.mode == "fit" else evaluate)(args)


if __name__ == "__main__":
    main()
