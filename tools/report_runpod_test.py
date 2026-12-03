"""Дополнительные срезы сохранённого прогона без запросов к модели."""
import argparse
import json
from collections import Counter
from pathlib import Path

from run_linker_benchmark import matched_linker_metrics, measured, read, write


def predictions(path):
    return {row['session_id']: row for row in
            (read(file) for file in (path / 'predictions').glob('*.json'))}


def span_key(entity):
    return entity['message_id'], entity['start'], entity['end'], entity['type']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--gemma-run', type=Path)
    args = parser.parse_args()
    rows = read(args.run / 'input-snapshot.json')['records']
    current = predictions(args.run)
    failures = [read(file) for file in (args.run / 'failures').glob('*.json')]
    report = dict(attempted=len(current) + len(failures), total=len(rows), completed=len(current),
                  errors=dict(Counter(row['error'] for row in failures)), family={})
    for family in sorted({row['family'] for row in rows}):
        selected = [row for row in rows if row['family'] == family]
        completed = [row for row in selected if row['session_id'] in current]
        group = dict(total=len(selected), completed=len(completed))
        if completed:
            group['alerts'] = measured(
                [dict(expected=row['expected_first_alert'], uncertain=row['final_uncertain']) for row in completed],
                [current[row['session_id']]['first_alert'] for row in completed])
            group['linker'] = matched_linker_metrics(
                [row['gold'] for row in completed], [current[row['session_id']] for row in completed])
        report['family'][family] = group
    if args.gemma_run:
        historical_source = read(args.gemma_run / 'input-snapshot.json')['records']
        historical = predictions(args.gemma_run / 'cached_gemma')
        historical_gold = {row['session_id']: row['gold'] for row in historical_source}
        if any(historical_gold.get(row['session_id']) != row['gold'] for row in rows):
            raise ValueError('Historical and current gold differ; comparison refused')
        common = [row for row in rows if row['session_id'] in current and row['session_id'] in historical]
        gold = []
        for row in common:
            sid = row['session_id']
            shared = ({span_key(e) for e in current[sid]['entities']} &
                      {span_key(e) for e in historical[sid]['entities']})
            gold.append({**row['gold'], 'entities': [e for e in row['gold']['entities'] if span_key(e) in shared]})
        report['historical_gemma_comparison'] = dict(
            common_sessions=len(common), historical_completed=len(historical),
            scope='same successful sessions, identical gold, same exact NER spans; no alert comparison: policies differ',
            gigachat=matched_linker_metrics(gold, [current[row['session_id']] for row in common]),
            gemma=matched_linker_metrics(gold, [historical[row['session_id']] for row in common]))
    write(args.run / 'diagnostics.json', report)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
