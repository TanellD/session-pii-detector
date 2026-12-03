"""Разбор сохранённых ответов линкера без API и исправления предсказаний."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from run_linker_benchmark import read, write


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    args = parser.parse_args()
    cache = {}
    for path in (args.run / 'api-response-cache').glob('*.json'):
        row = read(path)
        body = row['request']
        cache[path.stem] = (row, json.dumps(body, sort_keys=True, ensure_ascii=False),
                            json.loads(body['messages'][-1]['content']))
    failures = [read(path) for path in (args.run / 'failures').glob('*.json')]
    reasons = Counter(row['error'] for row in failures)
    missing = Counter()
    candidate_counts = Counter()
    samples = []
    first_message_failures = 0
    service_examples = []
    finishes = Counter()
    for failure in failures:
        if failure['message_index'] == 1:
            first_message_failures += 1
        found = None
        for row, encoded, request in cache.values():
            if request['message']['message_id'] != failure['message_index']:
                continue
            digest = hashlib.sha256((failure['session_id'] + encoded).encode()).hexdigest()
            if digest in cache and cache[digest][0] is row:
                found = row, request
                break
        if found is None:
            continue  # Normalization may fail before any request for this message.
        row, request = found
        choice = row['response']['choices'][0]
        finishes[choice.get('finish_reason')] += 1
        try:
            assignments = json.loads(choice['message']['content'])['assignments']
        except (ValueError, KeyError, TypeError):
            continue
        if failure['error'] == 'Linker must preserve all candidates':
            expected = {c['candidate_id'] for c in request['candidates']}
            actual = {a['candidate_id'] for a in assignments}
            missing['empty' if not assignments else 'partial'] += 1
            missing['missing_ids'] += len(expected - actual)
            candidate_counts[len(expected)] += 1
            if len(samples) < 3:
                samples.append(dict(session_id=failure['session_id'], message_index=failure['message_index'],
                                    expected=sorted(expected), returned=sorted(actual),
                                    completion_tokens=row['response'].get('usage', {}).get('completion_tokens')))
        elif failure['error'] == 'Invalid service contact':
            candidates = {c['candidate_id']: c for c in request['candidates']}
            for assignment in assignments:
                candidate = candidates[assignment['candidate_id']]
                if assignment['service_contact'] and (assignment['owners'] or candidate['type'] not in {'phone', 'email'}):
                    service_examples.append(dict(type=candidate['type'], has_owners=bool(assignment['owners'])))
    report = dict(total_sessions=read(args.run / 'baseline-metrics.json')['total'],
                  failed_sessions=len(failures), response_count=len(cache), errors=dict(reasons),
                  first_message_failures=first_message_failures,
                  candidate_omissions=dict(missing), omitted_request_candidate_counts=dict(candidate_counts),
                  omission_examples=samples, invalid_service_rows=service_examples,
                  failed_request_finish_reasons=dict(finishes),
                  scope='first terminal error per session; missing/partial answers are not repaired')
    write(args.run / 'contract-diagnostics.json', report)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
