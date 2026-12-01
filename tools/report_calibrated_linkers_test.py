"""Чтение калибровки и итогового test без моделей/API."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from evaluate_accumulation_benchmark import read, sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calibration", type=Path, required=True)
    parser.add_argument("--test-run", type=Path, required=True)
    parser.add_argument(
        "--runtime",
        type=Path,
        help="Optional grouped diagnostics using the canonical evaluator",
    )
    args = parser.parse_args()
    selection = read(args.calibration / "selection.json")
    summary = read(args.test_run / "summary.json")
    if summary["identity"]["calibration_sha256"] != sha(
        args.calibration / "selection.json"
    ):
        raise ValueError("Calibration changed after test started")
    if read(args.test_run / "frozen-validation-selection.json") != selection:
        raise ValueError("Frozen selection differs")
    test_ids = {
        r["session_id"] for r in read(args.test_run / "input-snapshot.json")["records"]
    }
    if test_ids & set(selection["session_ids"]):
        raise ValueError("Calibration/test overlap")
    result = dict(
        validation_sessions=selection["sessions"],
        test_sessions=len(test_ids),
        common_completed=summary["common_completed"],
        validation_test_disjoint=True,
        selection_unchanged=True,
        methods={},
    )
    for method, values in summary["methods"].items():
        validation = selection["methods"][method]["validation"]
        common = values["common"]["strategies"]["per_person"]
        all_completed = values["all_completed"]["strategies"]["per_person"]
        failures = [
            read(p)
            for p in (args.test_run / method / "failures").glob("*.json")
            if not (args.test_run / method / "predictions" / p.name).exists()
        ]
        n = values["completed"]
        result["methods"][method] = dict(
            policy=selection["methods"][method]["policy"],
            coverage=dict(
                completed=n,
                failed=len(failures),
                unattempted=len(test_ids) - n - len(failures),
            ),
            validation=validation,
            test_common=common,
            test_all_completed=all_completed,
            linker_common=values["linker_common"],
            failure_types=dict(Counter(f["error"] for f in failures)),
        )
    if args.runtime:
        runtime = args.runtime.resolve()
        sys.path[:0] = [str(runtime / "src"), str(runtime / "tools"), str(runtime)]
        from calibrate_cached_risk import measured
        from evaluate_accumulation_benchmark import aggregate
        from evaluate_gemma_linker import matched_linker_metrics

        rows = {
            r["session_id"]: r
            for r in read(args.test_run / "input-snapshot.json")["records"]
        }
        common = set.intersection(
            *(
                {p.stem for p in (args.test_run / m / "predictions").glob("*.json")}
                for m in summary["methods"]
            )
        )
        for method in result["methods"]:
            all_predictions = [
                read(p)
                for p in sorted((args.test_run / method / "predictions").glob("*.json"))
            ]
            if {p["session_id"] for p in all_predictions} - test_ids:
                raise ValueError("Prediction outside test split")
            selected = [p for p in all_predictions if p["session_id"] in common]
            expected = summary["methods"][method]
            if (
                aggregate(all_predictions, measured) != expected["all_completed"]
                or aggregate(selected, measured) != expected["common"]
            ):
                raise ValueError("Saved alert metrics differ from predictions")
            if (
                matched_linker_metrics(
                    [rows[p["session_id"]]["gold"] for p in selected], selected
                )
                != expected["linker_common"]
            ):
                raise ValueError("Saved linker metrics differ from predictions")
            predictions = [
                dict(
                    read(args.test_run / method / "predictions" / (sid + ".json")),
                    scenario=rows[sid]["mode"],
                )
                for sid in sorted(common)
            ]
            groups = {}
            for key in ("people_count", "length_group", "scenario"):
                groups[key] = {
                    str(value): aggregate(
                        [p for p in predictions if p[key] == value], measured
                    )
                    for value in sorted({p[key] for p in predictions}, key=str)
                }
            result["methods"][method]["groups"] = groups
        result["metrics_recomputed_from_predictions"] = True
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
