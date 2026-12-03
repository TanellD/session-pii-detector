"""Ограниченный подбор контракта на validation и проверка на следующих сессиях."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

from jsonschema import Draft202012Validator

from run_linker_benchmark import ROOT, api_settings, matched_linker_metrics, measured, read, write


def summarize(run, reference):
    identity, baseline_identity = read(run / 'identity.json'), read(reference / 'identity.json')
    for field in ['package_sha256', 'split', 'mode', 'policy_sha256', 'context_messages', 'model', 'session_workers']:
        if identity[field] != baseline_identity[field]:
            raise ValueError('Different controlled setting: ' + field)
    source = read(run / 'input-snapshot.json')['records']
    original = {r['session_id']: r for r in read(reference / 'input-snapshot.json')['records']}
    assert all(r == original[r['session_id']] for r in source)
    predicted = {p['session_id']: p for p in (read(f) for f in (run / 'predictions').glob('*.json'))}
    baseline = {p['session_id']: p for p in (read(f) for f in (reference / 'predictions').glob('*.json'))}
    failures = [read(f) for f in (run / 'failures').glob('*.json')]
    selected = {r['session_id'] for r in source}
    assert set(predicted).isdisjoint({f['session_id'] for f in failures})
    assert set(predicted) | {f['session_id'] for f in failures} == selected
    audit = Counter()
    for f in (run / 'api-response-cache').glob('*.json'):
        cached = read(f)
        choice = cached['response']['choices'][0]
        audit['responses'] += 1
        if choice['finish_reason'] != 'stop':
            audit['incomplete'] += 1
            continue
        value = json.loads(choice['message']['content'])
        Draft202012Validator(cached['request']['response_format']['json_schema']['schema']).validate(value)
        audit['schema_valid'] += 1
        rows = value['assignments']
        if isinstance(rows, dict):
            rows = rows.values()
        for row in rows:
            audit['assignments'] += 1
            audit['empty_owners'] += not row['owners']
    common = [r for r in source if r['session_id'] in predicted and r['session_id'] in baseline]
    common_metrics = {}
    for name, predictions in [('baseline', baseline), ('variant', predicted)]:
        ps = [predictions[r['session_id']] for r in common]
        common_metrics[name] = dict(linker=matched_linker_metrics([r['gold'] for r in common], ps),
            alerts=measured([dict(expected=r['expected_first_alert'], uncertain=r['final_uncertain']) for r in common],
                            [p['first_alert'] for p in ps]))
    previous_run = reference.parent / 'keyed-v2'
    previous = {p['session_id']: p for p in (read(f) for f in (previous_run / 'predictions').glob('*.json'))}
    common_three = [r for r in common if r['session_id'] in previous]
    three_way = {}
    for name, predictions in [('array-v1', baseline), ('keyed-v2', previous), ('variant', predicted)]:
        ps = [predictions[r['session_id']] for r in common_three]
        three_way[name] = dict(linker=matched_linker_metrics([r['gold'] for r in common_three], ps),
            alerts=measured([dict(expected=r['expected_first_alert'], uncertain=r['final_uncertain']) for r in common_three],
                            [p['first_alert'] for p in ps]))
    examples = []
    for record in source:
        if record['session_id'] not in predicted:
            continue
        prediction = predicted[record['session_id']]
        counts = matched_linker_metrics([record['gold']], [prediction])['counts']
        if counts.get('fp', 0) or counts.get('fn', 0):
            examples.append(dict(session_id=record['session_id'], pairwise_counts=counts,
                                 expected_first_alert=record['expected_first_alert'],
                                 predicted_first_alert=prediction['first_alert']))
        if len(examples) == 3:
            break
    return dict(metrics=read(run / 'baseline-metrics.json'), errors=dict(Counter(f['error'] for f in failures)),
                schema_audit=dict(audit), common_sessions=len(common), common=common_metrics,
                common_three_sessions=len(common_three), common_three=three_way,
                error_examples=examples,
                session_ids=[r['session_id'] for r in source])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--base-url')
    parser.add_argument('--report-only', action='store_true')
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / 'data'):
        parser.error('Output must be under data/')
    reference = ROOT / 'data/experiments/gigachat-schema-validation-20261202/array-v1'
    if args.report_only:
        plan = read(output / 'plan.json')
        report = {name: summarize(output / name, reference) for name in plan['completed']}
        tuning_ids = set(report['array-v3']['session_ids'])
        for name, result in report.items():
            if name.endswith('-confirmation'):
                if tuning_ids & set(result['session_ids']):
                    raise ValueError('Tuning and confirmation overlap')
            elif set(result['session_ids']) != tuning_ids:
                raise ValueError('Different tuning cohorts')
        write(output / 'comparison.json', report)
        print(json.dumps({n: dict(completed=r['metrics']['completed'], errors=r['errors'],
            common=r['common_sessions'], baseline_f1=r['common']['baseline']['linker']['f1'],
            variant_f1=r['common']['variant']['linker']['f1'], audit=r['schema_audit']) for n,r in report.items()}))
        return
    if output.exists():
        raise ValueError('Refusing to mix existing experiment')
    output.mkdir(parents=True)
    configs = {}
    for mode in ['array-v3', 'keyed-v3', 'keyed-v4']:
        config = read(ROOT / 'configs/linker-runpod-gigachat3-validation-keyed-v2.json')
        config.update(base_url=args.base_url, assignment_schema=mode, version='validation-ablation-' + mode)
        configs[mode] = output / (mode + '.json')
        write(configs[mode], config)
    settings = api_settings(configs['keyed-v3'], ROOT / '../../.env')
    request = Request(settings.base_url + '/models', headers={'Authorization': 'Bearer ' + settings.api_key,
                      'User-Agent': 'Mozilla/5.0 session-pii-benchmark/1.0'})
    for attempt in range(90):
        try:
            with urlopen(request, timeout=10) as response:
                assert any(m['id'] == settings.model for m in json.load(response)['data'])
            break
        except (URLError, TimeoutError):
            if attempt % 6 == 0:
                print('Waiting for model API; no generation warmup', flush=True)
            time.sleep(10)
    else:
        raise TimeoutError('Model startup deadline')
    package = ROOT / '../session-adapter-integration/data/experiments/cheap-linker-benchmark-v1-2026-11-26'
    plan = dict(completed=[], selection_size=64, confirmation_offset=64, confirmation_size=64,
                selection_rule='zero model failures, then maximum own pairwise F1; confirmation before promotion')
    results = {}

    def run(name, mode, offset):
        cmd = [sys.executable, '-u', '-X', 'utf8', str(ROOT / 'tools/run_linker_benchmark.py'),
               '--package', str(package), '--split', 'validation', '--mode', 'real-ner',
               '--api-config', str(configs[mode]), '--deployment-id', 'q4cw0m5v3oounv-' + name,
               '--session-workers', '4', '--limit', '64', '--offset', str(offset), '--run', str(output / name)]
        print('Starting ' + name, flush=True)
        write(output / 'plan.json', dict(plan, active=name, command=cmd))
        with (output / (name + '.log')).open('w', encoding='utf-8') as log:
            subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=900)
        results[name] = summarize(output / name, reference)
        plan['completed'].append(name)
        write(output / 'comparison.json', results)
        r = results[name]
        print(json.dumps(dict(name=name, completed=r['metrics']['completed'], errors=r['errors'],
                              common_f1=r['common']['variant']['linker']['f1'], audit=r['schema_audit'])), flush=True)

    for mode in configs:
        run(mode, mode, 0)
    eligible = [name for name,r in results.items()
                if not any(error != 'Unresolved cross-type overlap' for error in r['errors'])
                and r['schema_audit'].get('incomplete', 0) == 0]
    if eligible:
        winner = max(eligible, key=lambda n: results[n]['metrics']['linker']['f1'])
        plan['selected'] = winner
        write(output / 'selection.json', dict(winner=winner, tuning_results=results))
        run(winner + '-confirmation', winner, 64)
    write(output / 'plan.json', dict(plan, active=None, stage='complete'))


if __name__ == '__main__':
    main()
