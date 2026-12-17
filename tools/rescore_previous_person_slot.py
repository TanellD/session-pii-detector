"""Проверка PERSON-slot на сохранённом test предыдущего корпуса без API."""
import argparse
import shutil
from pathlib import Path

from rescore_person_slot import (ROOT, RUNTIME, RiskEvaluator, RiskPolicy,
                                 PersonSlotEvaluator, measured, read, write, sha)
import tune_runtime_risk as replay


def metrics(rows):
    value = measured(rows, [r['first_alert'] for r in rows])
    value['fp0_numerator'] = sum(r['expected'] is None and not r['uncertain']
                                 and r['first_alert'] is not None for r in rows)
    value['fp_negative_all_denominator'] = sum(r['expected'] is None for r in rows)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT/'data/experiments/linker-calibrated-heldout-final-2026-12-01')
    parser.add_argument('--selection', type=Path, default=ROOT/'data/experiments/linker-joint-weights-calibration-final-2026-12-01/selection.json')
    parser.add_argument('--baseline', type=Path, default=ROOT/'data/experiments/evaluation-protocol-2026-12-09/joint-frozen-test/report.json')
    parser.add_argument('--output', type=Path, default=ROOT/'data/experiments/previous-person-slot-2026-12-10')
    args = parser.parse_args()
    assert args.output.resolve().is_relative_to(ROOT/'data')
    assert not args.output.exists(), 'Use a new output directory'
    selection, baseline = read(args.selection), read(args.baseline)
    snapshot = read(args.source/'input-snapshot.json')
    assert selection['split'] == 'validation' and not selection['test_used']
    assert all(r['split'] == 'test' for r in snapshot['records'])
    assert not set(selection['session_ids']) & {r['session_id'] for r in snapshot['records']}
    assert sha(args.selection) == baseline['selection_sha256']
    assert sha(args.source/'input-snapshot.json') == baseline['test_snapshot_sha256']
    for path, digest in selection['runtime_sha256'].items():
        assert sha(RUNTIME/path) == digest, path
    methods = ('cached_gemma', 'context_rules')
    predictions = {m: {p.stem: read(p) for p in sorted((args.source/m/'predictions').glob('*.json'))} for m in methods}
    common = set.intersection(*(set(p) for p in predictions.values()))
    report = dict(scoring_version='person-single-slot-v1', api_calls=0,
                  mode='offline risk-only replay; original linker assignments',
                  weights_and_thresholds_unchanged=True, entity_assignments_unchanged=True,
                  selection_sha256=sha(args.selection), baseline_sha256=sha(args.baseline),
                  snapshot_sha256=sha(args.source/'input-snapshot.json'),
                  rule_sha256=sha(ROOT/'src/session_pii/risk_slots.py'),
                  script_sha256=sha(Path(__file__)),
                  test_sessions=len(snapshot['records']), common_completed=len(common), methods={})
    for method in methods:
        files = sorted((args.source/method/'predictions').glob('*.json'))
        assert {p.name: sha(p) for p in files} == baseline['methods'][method]['predictions_sha256']
        policy = RiskPolicy.model_validate(selection['methods'][method]['policy'])
        assert policy.model_dump() == baseline['methods'][method]['policy']
        before, after = [], []
        for record in snapshot['records']:
            sid = record['session_id']
            if sid not in predictions[method]:
                continue
            row = dict(session_id=sid, expected=record['expected_first_alert'], uncertain=record['final_uncertain'])
            # replay_actual uses input texts and saved assignments; labels only enter metrics.
            replay.RiskEvaluator = RiskEvaluator
            old = replay.replay_actual(record, predictions[method][sid], policy)
            replay.RiskEvaluator = PersonSlotEvaluator
            new = replay.replay_actual(record, predictions[method][sid], policy)
            before.append(dict(row, first_alert=old))
            after.append(dict(row, first_alert=new))
        replay.RiskEvaluator = RiskEvaluator
        def summary(rows):
            return dict(test_common=metrics([r for r in rows if r['session_id'] in common]),
                        test_all_completed=metrics(rows))
        old_metrics, new_metrics = summary(before), summary(after)
        for key, value in old_metrics.items():
            assert value == baseline['methods'][method][key], (method, key)
        changes = [dict(session_id=a['session_id'], expected=a['expected'], before=a['first_alert'], after=b['first_alert'])
                   for a, b in zip(before, after) if a['first_alert'] != b['first_alert']]
        report['methods'][method] = dict(completed=len(after), failed=baseline['methods'][method]['failed'],
            unattempted=baseline['methods'][method]['unattempted'], baseline_reproduced_exactly=True,
            policy=policy.model_dump(), before=old_metrics, after=new_metrics, changed_first_alerts=changes)
        write(args.output/(method+'-predictions.json'), after)
    write(args.output/'report.json', report)
    shutil.copy2(args.selection, args.output/'frozen-selection.json')
    shutil.copy2(ROOT/'src/session_pii/risk_slots.py', args.output/'risk_slots.py')
    shutil.copy2(Path(__file__), args.output/Path(__file__).name)
    print(str(args.output/'report.json'))


if __name__ == '__main__':
    main()
