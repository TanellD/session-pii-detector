"""Отдельные пороги линкеров на строго одинаковом validation, без моделей."""

import argparse
import json
from pathlib import Path
import shutil
import sys

from evaluate_accumulation_benchmark import read, sha, write


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--comparison", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    runtime, source, output = (
        args.runtime.resolve(),
        args.comparison.resolve(),
        args.output.resolve(),
    )
    root = Path(__file__).resolve().parents[1]
    if output.exists() or not output.is_relative_to(root / "data"):
        raise ValueError("Use a new output under data/")
    sys.path[:0] = [str(runtime / "src"), str(runtime / "tools"), str(runtime)]
    import numpy as np
    from session_pii.risk import RiskPolicy
    from tune_runtime_risk import prepare, Replay, objective, policy_from, replay_actual
    from calibrate_cached_risk import measured

    summary = read(source / "summary.json")
    snapshot = read(source / "input-snapshot.json")
    if any(r["split"] != "validation" for r in snapshot["records"]):
        raise ValueError("Threshold selection accepts validation only")
    baseline = RiskPolicy.model_validate(read(source / "policy.json"))
    keys = sorted(baseline.weights)
    initial = (
        np.array([round(baseline.weights[k] * 100) for k in keys]),
        round(baseline.person_threshold * 100),
        round(baseline.unknown_threshold * 100),
    )
    methods, replays, records = {}, {}, {}
    ids = None
    for method in ("cached_gemma", "context_rules"):
        predictions = read(source / (method + "-predictions.json"))
        if any(r["status"] != "complete" for r in predictions):
            raise ValueError("Input comparison must have completed predictions")
        by_id = {
            r["session_id"]: dict(r, first_alert=r["predictions"]["per_person"])
            for r in predictions
        }
        if ids is not None and set(by_id) != ids:
            raise ValueError("Methods have different calibration sessions")
        ids = set(by_id)
        selected, prepared = [], []
        for row in snapshot["records"]:
            if row["session_id"] not in ids:
                continue
            record = dict(
                row,
                bucket=f"people-{row['people_count']}/{row['length_group']}",
                calculator_assessment=dict(
                    messages=[dict(annotation_uncertain=row["final_uncertain"])]
                ),
            )
            selected.append(
                dict(
                    record,
                    expected=row["expected_first_alert"],
                    uncertain=row["final_uncertain"],
                )
            )
            prepared.append(prepare(record, by_id[row["session_id"]], baseline))
        replay = Replay(prepared, keys)
        if list(replay.predict(*initial)) != [
            by_id[r["session_id"]]["first_alert"] or 0 for r in selected
        ]:
            raise ValueError("Fast replay differs from source baseline")
        replays[method], records[method] = replay, selected
        methods[method] = by_id
    # Одна сетка и одинаковые ограничения, включая общий порог отключения скора.
    minimum = max(
        round(v * 100)
        for k, v in baseline.weights.items()
        if k
        not in {
            "fi",
            "io",
            "fo",
            "fio",
            "passport",
            "snils",
            "individual_inn",
            "bank_card",
        }
    )
    cap = max(
        200,
        *(int(r.features.sum(axis=1).max(initial=0)) * 100 for r in replays.values()),
    )
    grid = sorted(set(range(minimum, 201, 5)) | {cap})
    output.mkdir(parents=True)
    shutil.copyfile(Path(__file__), output / "calibration-script.py")
    reports = {}
    for method, replay in replays.items():
        best, best_rank = None, None
        for person in grid:
            for unknown in grid:
                params = initial[0], person, unknown
                rank = (
                    *objective(replay.gold, replay.predict(*params)),
                    -abs(person - initial[1]) - abs(unknown - initial[2]),
                )
                if best_rank is None or rank > best_rank:
                    best, best_rank = params, rank
        policy = policy_from(best, baseline, keys, "common-validation-" + method)
        actual = [
            replay_actual(row, methods[method][row["session_id"]], policy)
            for row in records[method]
        ]
        if actual != [int(v) or None for v in replay.predict(*best)]:
            raise ValueError("Selected threshold replay differs from RiskEvaluator")
        write(output / (method + "-policy.json"), policy.model_dump())
        reports[method] = dict(
            policy=policy.model_dump(),
            validation=measured(records[method], actual),
            first_alerts={
                row["session_id"]: value for row, value in zip(records[method], actual)
            },
            prediction_sha256=sha(source / (method + "-predictions.json")),
        )
    selection = dict(
        split="validation",
        sessions=len(ids),
        session_ids=sorted(ids),
        thresholds_only=True,
        weights_changed=False,
        test_used=False,
        grid=[v / 100 for v in grid],
        candidates_per_method=len(grid) ** 2,
        objective="F2-timely, tie F2-session, tie minimum L1 threshold change; stable ascending grid",
        constraints="no single raw non-red fact alerts; red and combination rules unchanged",
        source_comparison_identity=summary["identity"],
        script_sha256=sha(Path(__file__)),
        methods=reports,
    )
    write(output / "selection.json", selection)
    print(
        json.dumps(
            dict(
                sessions=len(ids),
                candidates_per_method=len(grid) ** 2,
                policies={
                    k: dict(
                        person=v["policy"]["person_threshold"],
                        unknown=v["policy"]["unknown_threshold"],
                        validation_f2=v["validation"]["timely"]["f2"],
                    )
                    for k, v in reports.items()
                },
            ),
            indent=2,
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
