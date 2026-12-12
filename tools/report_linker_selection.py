"""Сравнить завершённые прогоны run_linker_benchmark без запросов к моделям."""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from evaluate_session_alerts import summarize_offsets
from report_runpod_test import span_key
from run_linker_benchmark import ROOT, matched_linker_metrics, measured, read, sha, write


@dataclass(frozen=True)
class Run:
    identity: dict
    records: dict
    predictions: dict
    failures: dict
    timing: dict
    performance: dict | None


def index(rows):
    indexed = {}
    for row in rows:
        sid = row['session_id']
        if sid in indexed:
            raise ValueError(f'Duplicate session ID: {sid}')
        indexed[sid] = row
    return indexed


def read_run(path):
    identity = read(path / 'identity.json')
    records = index(read(path / 'input-snapshot.json')['records'])
    predictions = index(read(file) for file in (path / 'predictions').glob('*.json'))
    failures = index(read(file) for file in (path / 'failures').glob('*.json'))
    if predictions.keys() & failures.keys() or predictions.keys() | failures.keys() != records.keys():
        raise ValueError(f'{path}: expected exactly one outcome per input session')
    if set(identity['selected_session_ids']) != records.keys():
        raise ValueError(f'{path}: selected session IDs differ from snapshot')
    metrics = read(path / 'baseline-metrics.json')
    if (metrics['total'], metrics['completed'], metrics['failed']) != (
        len(records), len(predictions), len(failures)
    ):
        raise ValueError(f'{path}: stale baseline-metrics.json; refresh it with --report-only')
    return Run(identity, records, predictions, failures, metrics['timing'], metrics.get('performance'))


def failure_kind(failure):
    error, kind = failure['error'], failure['error_type']
    if error == 'Unresolved cross-type overlap':
        return 'normalization'
    if kind == 'HTTPError':
        return 'http'
    if kind in {'URLError', 'TimeoutError', 'ConnectionError', 'RemoteDisconnected'}:
        return 'transport'
    if error == 'Incomplete linker completion':
        return 'incomplete_generation'
    if kind == 'JSONDecodeError' or error.startswith((
        'Missing linker JSON', 'Duplicate linker JSON key', 'Invalid linker response',
        'Invalid linker assignment', 'Invalid or duplicate linker assignment',
        'Invalid keyed linker assignment', 'Invalid linker owners', 'Linker must preserve',
        'New linker owner', 'Unknown person ID from linker', 'Invalid service contact',
    )):
        return 'contract'
    return 'other'


def quality(rows, predictions, *, attribute_type=None):
    targets = [dict(expected=row['expected_first_alert'], uncertain=row['final_uncertain']) for row in rows]
    alerts = measured(targets, [pred['first_alert'] for pred in predictions])
    alerts['offsets'] = summarize_offsets(alerts['offsets'])
    return dict(alerts=alerts, pairwise=matched_linker_metrics(
        [row['gold'] for row in rows], predictions, attribute_type=attribute_type
    ))


def slices(rows):
    groups = defaultdict(lambda: defaultdict(list))
    for row in rows:
        for field in ('people_count', 'difficulty', 'length_group', 'family', 'mode', 'mechanism'):
            if row.get(field) is not None:
                groups[field][str(row[field])].append(row)
        for kind in sorted({span['type'] for span in row['gold']['entities']}):
            groups['gold_class'][kind].append(row)
    return groups


def describe(rows, run, *, attribute_type=None):
    success = [row for row in rows if row['session_id'] in run.predictions]
    failures = [run.failures[row['session_id']] for row in rows if row['session_id'] in run.failures]
    return dict(
        total=len(rows), completed=len(success), failed=len(failures),
        failure_kinds=dict(Counter(failure_kind(failure) for failure in failures)),
        quality=quality(success, [run.predictions[row['session_id']] for row in success],
                        attribute_type=attribute_type) if success else None,
    )


def describe_slices(rows, runs):
    return {
        dimension: {
            key: {name: describe(group, run, attribute_type=key if dimension == 'gold_class' else None)
                  for name, run in runs.items()}
            for key, group in sorted(groups.items())
        }
        for dimension, groups in slices(rows).items()
    }


def error_examples(rows, run):
    examples = {}
    for row in rows:
        sid = row['session_id']
        if sid in run.failures:
            failure = run.failures[sid]
            examples.setdefault(failure_kind(failure), dict(session_id=sid, message=failure.get('message_index')))
            continue
        pred = run.predictions[sid]
        got, want = pred['first_alert'], row['expected_first_alert']
        counts = matched_linker_metrics([row['gold']], [pred])['counts']
        case = dict(session_id=sid, expected_first_alert=want, predicted_first_alert=got, pairwise_counts=counts)
        if counts['fp']:
            examples.setdefault('false_pair', case)
        if counts['fn']:
            examples.setdefault('missed_pair', case)
        if got != want:
            kind = ('missed_alert' if got is None else 'false_alert' if want is None
                    else 'early_alert' if got < want else 'late_alert')
            examples.setdefault(kind, case)
    return examples


def compare(runs):
    reference = next(iter(runs.values()))
    rows = list(reference.records.values())
    common = [row for row in rows if all(row['session_id'] in run.predictions for run in runs.values())]
    for name, run in runs.items():
        for field in ('package_sha256', 'split', 'mode', 'context_messages'):
            if run.identity[field] != reference.identity[field]:
                raise ValueError(f'{name}: incompatible {field}')
        if run.records != reference.records:
            raise ValueError(f'{name}: input snapshots differ')
        for row in common:
            sid = row['session_id']
            expected = {span_key(span) for span in reference.predictions[sid]['entities']}
            actual = {span_key(span) for span in run.predictions[sid]['entities']}
            if actual != expected:
                raise ValueError(f'{name}: different normalized candidates in {sid}')
    report = dict(
        mode=reference.identity['mode'], split=reference.identity['split'],
        total=len(rows), common_completed=len(common),
        class_slice='Alerts on sessions containing the gold class; pairwise on pairs touching that class',
        runs={name: dict(identity=run.identity, coverage=describe(rows, run), timing=run.timing,
                         performance=run.performance, error_examples=error_examples(rows, run))
              for name, run in runs.items()},
        slices=describe_slices(rows, runs),
    )
    if len(runs) > 1:
        report['common'] = dict(
            methods={name: describe(common, run) for name, run in runs.items()},
            slices=describe_slices(common, runs),
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='append', required=True, metavar='NAME=PATH')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    paths = {}
    for value in args.run:
        name, _, raw_path = value.partition('=')
        if not name or not raw_path or name in paths:
            parser.error('--run requires a unique NAME=PATH')
        paths[name] = Path(raw_path).resolve()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / 'data'):
        parser.error('Output must be under data/')
    if output.exists() or any(output.is_relative_to(path) for path in paths.values()):
        parser.error('Write the report to a new file outside the run directories')
    report = compare({name: read_run(path) for name, path in paths.items()})
    report['reporter_sha256'] = sha(Path(__file__))
    write(output, report)
    print(f"{report['common_completed']}/{report['total']} common completed sessions; {output}")


if __name__ == '__main__':
    main()
