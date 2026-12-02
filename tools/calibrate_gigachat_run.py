"""Подбор риска GigaChat только на validation; отдельная оценка сохранённого test."""
import argparse
from collections import Counter
from pathlib import Path

import numpy as np

from run_linker_benchmark import ROOT, read, write, sha
from calibrate_common_linker_weights import prepare_rows, search
from calibrate_cached_risk import measured
from session_pii.risk import RiskPolicy
from tune_runtime_risk import Replay, prepare, replay_actual, objective, policy_from


def load(run):
    snapshot = read(run / 'input-snapshot.json')
    predictions = {p.stem: read(p) for p in (run / 'predictions').glob('*.json')}
    failures = [read(p) for p in (run / 'failures').glob('*.json')]
    ids = {r['session_id'] for r in snapshot['records']}
    bad = {r['session_id'] for r in failures}
    if set(predictions) & bad or set(predictions) | bad != ids:
        raise ValueError('Incomplete or conflicting outcomes')
    return snapshot, predictions, failures


def replay(run, policy):
    snapshot, predictions, failures = load(run)
    records, features = prepare_rows(snapshot, predictions, policy, prepare)
    keys = sorted(policy.weights)
    params = (np.array([round(policy.weights[k] * 100) for k in keys]),
              round(policy.person_threshold * 100), round(policy.unknown_threshold * 100))
    fast = [int(v) or None for v in Replay(features, keys).predict(*params)]
    actual = [replay_actual(r, predictions[r['session_id']], policy) for r in records]
    if fast != actual:
        raise ValueError('Fast replay differs from RiskEvaluator')
    metrics = measured([dict(expected=r['expected_first_alert'], uncertain=r['final_uncertain']) for r in records], actual)
    return dict(total=len(snapshot['records']), completed=len(records), failed=len(failures),
                errors=dict(Counter(r['error'] for r in failures)), metrics=metrics,
                alerts=[dict(session_id=r['session_id'], first_alert=a) for r,a in zip(records, actual)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['fit', 'evaluate'])
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--selection', type=Path, required=True)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    identity = read(args.run / 'identity.json')
    if args.mode == 'fit':
        snapshot, predictions, failures = load(args.run)
        if identity['split'] != 'validation' or any(r['split'] != 'validation' for r in snapshot['records']):
            raise ValueError('Fit accepts validation only')
        if args.selection.exists():
            raise ValueError('Refusing to overwrite frozen selection')
        baseline = RiskPolicy.model_validate(read(args.run / 'baseline-policy.json'))
        records, features = prepare_rows(snapshot, predictions, baseline, prepare)
        keys = sorted(baseline.weights)
        engine = Replay(features, keys)
        initial = (np.array([round(baseline.weights[k] * 100) for k in keys]),
                   round(baseline.person_threshold * 100), round(baseline.unknown_threshold * 100))
        if [int(v) or None for v in engine.predict(*initial)] != [predictions[r['session_id']]['first_alert'] for r in records]:
            raise ValueError('Baseline replay mismatch')
        cap = max(200, int(engine.features.sum(axis=1).max(initial=0)) * 100)
        grid = sorted(set(range(5, 201, 5)) | {cap})
        chosen, thresholds, evaluated = search(engine, keys, initial, grid, 20261201, 1500, objective)
        policy = policy_from(chosen, baseline, keys, 'gigachat-array-v3-validation-joint')
        result = dict(split='validation', identity=identity, session_ids=[r['session_id'] for r in snapshot['records']],
                      policy=policy.model_dump(), seed=20261201, trials=1500, threshold_grid=grid,
                      baseline=baseline.model_dump(), weight_grid=list(range(5, 101, 5)),
                      constraints='non-red 0.05..1.00, each <= both thresholds; red and absent classes fixed',
                      support={k:dict(fixed=(k in {'passport','snils','individual_inn','bank_card'} or not engine.features[:,i].any()),
                                      validation_sessions=sum(any(state['features'].get(k,0) for step in f['steps'] for state in step) for f in features))
                               for i,k in enumerate(keys)},
                      source_sha256={str(p.relative_to(ROOT)):sha(p) for p in [Path(__file__), ROOT/'tools/calibrate_common_linker_weights.py', ROOT/'tools/tune_runtime_risk.py']},
                      evaluated=evaluated, criterion='F2-timely, then F2-session, then minimum L1 deviation',
                      validation=replay(args.run, policy),
                      input_snapshot_sha256=sha(args.run / 'input-snapshot.json'),
                      prediction_sha256={p.name:sha(p) for p in sorted((args.run / 'predictions').glob('*.json'))})
        write(args.selection, result)
        print('Frozen validation selection: ' + str(args.selection), flush=True)
    else:
        selection = read(args.selection)
        if identity['split'] != 'test' or not args.output:
            raise ValueError('Evaluate requires test and --output')
        snapshot, _, _ = load(args.run)
        if set(selection['session_ids']) & {r['session_id'] for r in snapshot['records']}:
            raise ValueError('Validation/test overlap')
        for field in ['package_sha256', 'model', 'assignment_schema', 'prompt_sha256', 'runtime_sha256', 'context_messages']:
            if identity[field] != selection['identity'][field]:
                raise ValueError('Validation/test identity mismatch: ' + field)
        policy = RiskPolicy.model_validate(selection['policy'])
        write(args.output, dict(selection_sha256=sha(args.selection), frozen_selection=selection,
                               validation_test_disjoint=True, test=replay(args.run, policy)))
        print('Calibrated test report: ' + str(args.output), flush=True)


if __name__ == '__main__':
    main()
