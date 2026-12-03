"""Пересчёт полного GigaChat и сравнение с сохранённой Gemma без API."""
import argparse
from collections import Counter
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from run_linker_benchmark import read, write, sha, matched_linker_metrics, measured
from report_runpod_test import predictions, span_key
from tune_runtime_risk import replay_actual
from session_pii.risk import RiskPolicy


def audit(run):
    result = Counter()
    for path in (run / 'api-response-cache').glob('*.json'):
        value = read(path)
        choice = value['response']['choices'][0]
        result['responses'] += 1
        if choice['finish_reason'] != 'stop':
            result['incomplete'] += 1
            continue
        schema = value['request']['response_format']['json_schema']['schema']
        Draft202012Validator(schema).validate(json.loads(choice['message']['content']))
        result['schema_valid'] += 1
    return dict(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--gemma-run', type=Path, required=True)
    parser.add_argument('--gemma-selection', type=Path, required=True)
    parser.add_argument('--gemma-test-report', type=Path, required=True)
    args = parser.parse_args()
    report = dict(method='GigaChat3 BF16 array-v3', splits={})
    all_ids = {}
    for split in ['validation', 'test']:
        run = args.run / split
        source = read(run / 'input-snapshot.json')['records']
        ids = {r['session_id'] for r in source}
        current = predictions(run)
        failures = [read(p) for p in (run / 'failures').glob('*.json')]
        failed = {r['session_id'] for r in failures}
        if set(current) & failed or set(current) | failed != ids:
            raise ValueError('Incomplete outcomes')
        all_ids[split] = ids
        report['splits'][split] = dict(metrics=read(run / 'baseline-metrics.json'), schema_audit=audit(run),
            identity=read(run / 'identity.json'), errors=dict(Counter(r['error'] for r in failures)))
    if all_ids['validation'] & all_ids['test']:
        raise ValueError('Validation/test overlap')
    calibrated = read(args.run / 'calibrated-test.json')
    if sha(args.run / 'selection.json') != calibrated['selection_sha256']:
        raise ValueError('Frozen policy hash mismatch')
    report['calibration'] = calibrated
    current = predictions(args.run / 'test')
    historical_identity = read(args.gemma_run / 'identity.json')
    current_identity = report['splits']['test']['identity']
    for field in ['package_sha256', 'prompt_sha256', 'context_messages']:
        if historical_identity[field] != current_identity[field]:
            raise ValueError('Historical/current contract differs: ' + field)
    historical = predictions(args.gemma_run / 'cached_gemma')
    historical_source = read(args.gemma_run / 'input-snapshot.json')['records']
    historical_rows = {r['session_id']: r for r in historical_source}
    historical_gold = {r['session_id']: r['gold'] for r in historical_source}
    source = read(args.run / 'test/input-snapshot.json')['records']
    if any(historical_gold.get(r['session_id']) != r['gold'] for r in source):
        raise ValueError('Gemma and GigaChat gold differ')
    if any(any(r[key] != historical_rows[r['session_id']][key] for key in ['expected_first_alert', 'final_uncertain']) for r in source):
        raise ValueError('Gemma and GigaChat alert targets differ')
    common = [r for r in source if r['session_id'] in current and r['session_id'] in historical]
    shared_gold = []
    identical_ner = 0
    for r in common:
        sid = r['session_id']
        a, b = {span_key(e) for e in current[sid]['entities']}, {span_key(e) for e in historical[sid]['entities']}
        identical_ner += a == b
        shared_gold.append(dict(r['gold'], entities=[e for e in r['gold']['entities'] if span_key(e) in a & b]))
    gemma_selection = read(args.gemma_selection)
    gemma_policy = RiskPolicy.model_validate(gemma_selection['methods']['cached_gemma']['policy'])
    historical_report = read(args.gemma_test_report / 'report.json')
    if historical_report['selection_sha256'] != sha(args.gemma_selection):
        raise ValueError('Historical Gemma policy hash mismatch')
    saved_alerts = {r['session_id']:r['first_alert'] for r in read(args.gemma_test_report / 'cached_gemma-predictions.json')}
    actual_gemma = {sid:replay_actual(historical_rows[sid], p, gemma_policy) for sid,p in historical.items()}
    if actual_gemma != saved_alerts:
        raise ValueError('Historical Gemma calibrated alert replay mismatch')
    if set(gemma_selection['session_ids']) & all_ids['test']:
        raise ValueError('Historical calibration intersects test')
    giga_alerts = {r['session_id']: r['first_alert'] for r in calibrated['test']['alerts']}
    methods = {}
    for name, pred in [('gigachat', current), ('gemma', historical)]:
        alerts = ([giga_alerts[r['session_id']] for r in common] if name == 'gigachat' else
                  [actual_gemma[r['session_id']] for r in common])
        methods[name] = dict(pairwise=matched_linker_metrics(shared_gold, [pred[r['session_id']] for r in common]),
            calibrated_alerts=measured([dict(expected=r['expected_first_alert'], uncertain=r['final_uncertain']) for r in common], alerts))
    report['historical_gemma_comparison'] = dict(common_sessions=len(common), identical_ner_sessions=identical_ner,
        gigachat_completed=len(current), gemma_completed=len(historical), methods=methods,
        gemma_selection_sha256=sha(args.gemma_selection), gemma_validation_sessions=gemma_selection['sessions'],
        historical_risk_replay_verified_sessions=len(actual_gemma),
        same_package_prompt_context_verified=True,
        gigachat_validation_sessions=calibrated['frozen_selection']['validation']['completed'],
        scope='identical gold; pairwise on shared exact spans; separately calibrated policies, training coverage differs; Gemma not rerun')
    examples = []
    for record in source:
        sid = record['session_id']
        if sid not in current:
            continue
        counts = matched_linker_metrics([record['gold']], [current[sid]])['counts']
        if counts.get('fp', 0) or counts.get('fn', 0):
            examples.append(dict(session_id=sid, pairwise_counts=counts,
                                 expected_first_alert=record['expected_first_alert'],
                                 calibrated_first_alert=giga_alerts[sid]))
        if len(examples) == 3:
            break
    report['error_examples'] = examples
    write(args.run / 'report.json', report)
    print(json.dumps(dict(splits={s:dict(completed=r['metrics']['completed'], failed=r['metrics']['failed'],
        pairwise=r['metrics']['linker']['f1'], errors=r['errors'], audit=r['schema_audit']) for s,r in report['splits'].items()},
        calibrated_test=calibrated['test']['metrics']['timely'],
        common=len(common), methods={n:dict(pairwise=v['pairwise']['f1'], timely=v['calibrated_alerts']['timely']) for n,v in methods.items()})))


if __name__ == '__main__':
    main()
