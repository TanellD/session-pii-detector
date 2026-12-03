"""Сравнение двух сохранённых контрактов на одинаковой выборке и политике."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

from run_linker_benchmark import matched_linker_metrics, measured, read, write


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--old-run', type=Path, required=True)
    parser.add_argument('--new-run', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    runs = {'array-v1': args.old_run, 'keyed-v2': args.new_run}
    snapshots = {name: read(path / 'input-snapshot.json') for name, path in runs.items()}
    if snapshots['array-v1'] != snapshots['keyed-v2']:
        raise ValueError('Different input/gold snapshots')
    identities = {name: read(path / 'identity.json') for name, path in runs.items()}
    for field in ['package_sha256', 'split', 'mode', 'policy_sha256', 'context_messages', 'model',
                  'session_workers', 'runner_sha256', 'runtime_sha256', 'selected_session_ids']:
        if identities['array-v1'][field] != identities['keyed-v2'][field]:
            raise ValueError('Different controlled setting: ' + field)
    source = snapshots['array-v1']['records']
    selected = {row['session_id'] for row in source}
    predictions = {}
    report = dict(split=identities['array-v1']['split'], total=len(source), methods={})
    for name, run in runs.items():
        predictions[name] = {p['session_id']: p for p in
                             (read(file) for file in (run / 'predictions').glob('*.json'))}
        failures = [read(file) for file in (run / 'failures').glob('*.json')]
        failed_ids = {row['session_id'] for row in failures}
        if set(predictions[name]) & failed_ids or set(predictions[name]) | failed_ids != selected:
            raise ValueError('Incomplete or conflicting outcomes: ' + name)
        report['methods'][name] = dict(metrics=read(run / 'baseline-metrics.json'),
                                      errors=dict(Counter(row['error'] for row in failures)))
        schema_audit = Counter()
        ownership = Counter()
        by_type = defaultdict(Counter)
        for file in (run / 'api-response-cache').glob('*.json'):
            cached = read(file)
            choice = cached['response']['choices'][0]
            schema_audit['responses'] += 1
            if choice['finish_reason'] != 'stop':
                schema_audit['incomplete'] += 1
                continue
            try:
                value = json.loads(choice['message']['content'])
                Draft202012Validator(cached['request']['response_format']['json_schema']['schema']).validate(value)
                schema_audit['schema_valid'] += 1
                request = json.loads(cached['request']['messages'][-1]['content'])
                candidates = {c['candidate_id']: c for c in request['candidates']}
                known = {p['person_id'] for p in request['known_people']}
                assignments = value['assignments']
                if isinstance(assignments, dict):
                    assignments = [dict(candidate_id=k, **v) for k, v in assignments.items()]
                ownership['calls'] += 1
                ownership['calls_with_known_people'] += bool(known)
                for assignment in assignments:
                    owners = assignment['owners']
                    kind = candidates[assignment['candidate_id']]['type']
                    ownership['assignments'] += 1
                    by_type[kind]['assignments'] += 1
                    ownership['empty_owners'] += not owners
                    by_type[kind]['empty_owners'] += not owners
                    ownership['existing_owner_assignments'] += any(owner in known for owner in owners)
                    ownership['new_owner_assignments'] += any(owner.startswith('new:') for owner in owners)
            except (ValueError, TypeError, ValidationError):
                schema_audit['schema_invalid'] += 1
        report['methods'][name]['schema_audit'] = dict(schema_audit)
        report['methods'][name]['ownership_behavior'] = dict(counts=dict(ownership), by_type=dict(by_type),
            scope='schema-valid stopped responses; own workloads and states differ; empty owners is not necessarily an error')
    common = [row for row in source if all(row['session_id'] in p for p in predictions.values())]
    report['common_sessions'] = len(common)
    report['common_session_ids'] = [row['session_id'] for row in common]
    for name in runs:
        pred = [predictions[name][row['session_id']] for row in common]
        report['methods'][name]['common'] = dict(
            alerts=measured([dict(expected=row['expected_first_alert'], uncertain=row['final_uncertain'])
                             for row in common], [row['first_alert'] for row in pred]),
            linker=matched_linker_metrics([row['gold'] for row in common], pred))
    write(args.output, report)
    print(json.dumps(dict(total=report['total'], common_sessions=len(common), methods={name:dict(
        completed=data['metrics']['completed'], failed=data['metrics']['failed'], errors=data['errors'],
        own_pairwise=data['metrics'].get('linker', {}).get('f1'),
        own_timely=data['metrics'].get('alerts', {}).get('timely', {}).get('f2'),
        common_pairwise=data['common']['linker']['f1'], common_timely=data['common']['alerts']['timely']['f2'],
        timing=data['metrics']['timing'], performance=data['metrics'].get('performance'), schema_audit=data['schema_audit'])
        for name, data in report['methods'].items()}), ensure_ascii=False))


if __name__ == '__main__':
    main()
