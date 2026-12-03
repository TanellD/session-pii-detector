"""Сверить и пересчитать метрики завершённого прогона Caila без вызовов API."""

import argparse
from collections import Counter
import json
from pathlib import Path

import validate_caila_linkers as runner
from caila_linker_benchmark import load_package, match_metrics

GEMMA = 'google/gemma-4-26b-a4b-it'
MUSE = 'meta/muse-glimmer-30b'
GIGACHAT = 'gigachat-3-10b'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checked_results(run, summary, session_ids):
    identity = summary['identity']
    require(set(summary['models']) == set(runner.MODELS), 'Не совпадает список моделей')
    results = {}
    for model in runner.MODELS:
        checkpoint = run / model.replace('/', '--') / 'checkpoint.json'
        route = identity['model_routes'][model]
        if model == MUSE:
            checkpoint = run / 'muse-merged-checkpoint.json'
        if model == GEMMA:
            require(route['routed_model'] == 'just-ai/openrouter-proxy/' + GEMMA, 'Не совпадает маршрут Gemma')
            checkpoint = run / 'google--gemma-4-26b-a4b-it-paid' / 'checkpoint.json'
        require(summary['worker_outcomes'][model]['status'] == 'attempted', f'Прогон не завершён: {model}')
        state = read(checkpoint)
        expected = {key: value for key, value in identity.items() if key != 'model_routes'}
        expected.update(models=[model], endpoint=route['endpoint'])
        if route['routed_model'] != model:
            expected.update(routed_model=route['routed_model'], route_launcher_sha256=route['route_launcher_sha256'])
        require(state['identity'] == expected, f'Не совпадает конфигурация чекпойнта: {model}')
        rows = state['results'][model]
        require(set(rows) == session_ids, f'Не совпадают сессии чекпойнта: {model}')
        require(all(row['status'] in {'complete', 'failed'} for row in rows.values()),
                f'Неизвестный статус сессии: {model}')
        results[model] = rows
    return results


def summarize_model(row, common, sessions):
    calls = [call for session in sessions.values() for call in session['calls']]
    costs = [call['mlp_cost'] for call in calls if type(call.get('mlp_cost')) in (int, float)]
    return dict(selected=row['selected'], completed=row['completed'], unattempted=row['unattempted'],
                calls=row['calls'], responses_received=row['responses_received'], valid_assignments=row['valid_assignments'],
                pairwise_f1=row['pairwise_completed']['f1'], matched_mentions=row['pairwise_completed']['matched_mentions'],
                timely_f2=row['alerts_completed']['timely']['f2'], session_f2=row['alerts_completed']['session']['f2'],
                fp0=row['alerts_completed']['fp0'],
                timely_counts={key: row['alerts_completed']['timely'][key] for key in ('tp', 'fp', 'fn', 'tn')},
                common_pairwise_f1=common.get('pairwise_common', {}).get('f1'),
                common_matched_mentions=common.get('pairwise_common', {}).get('matched_mentions'),
                common_timely_f2=common.get('alerts_common', {}).get('timely', {}).get('f2'),
                errors=Counter(row['failed'].values()), median_seconds=row['median_valid_call_seconds'],
                costed_calls=len(costs), rubles=round(sum(costs), 6))


def alert_examples(records, results):
    examples = {}
    for row in records:
        sid = row['session_id']
        session = results[sid]
        if session['status'] != 'complete':
            continue
        expected, actual = row['expected_first_alert'], session['first_alert']
        if expected == actual:
            continue
        if expected is None:
            category = 'negative'
        elif actual is None:
            category = 'missed'
        else:
            category = 'early' if actual < expected else 'late'
        examples.setdefault(category, dict(session_id=sid, expected=expected, actual=actual))
    return examples


def summarize(archive, run, runtime):
    saved = read(run / 'summary.json')
    identity = saved['identity']
    require(identity['split'] == 'validation' and identity['mode'] == 'real-ner',
            'Ожидается прогон validation в режиме real-ner')
    for relative_path, digest in identity['runtime_sha256'].items():
        require(runner.sha256((runtime / relative_path).read_bytes()) == digest,
                f'Не совпадает SHA-256 runtime: {relative_path}')
    for name, field in (('validate_caila_linkers.py', 'script_sha256'),
                        ('caila_linker_benchmark.py', 'package_adapter_sha256')):
        require(runner.sha256(Path(__file__).with_name(name).read_bytes()) == identity[field],
                f'Не совпадает SHA-256 оценщика: {name}')
    runner.configure_runtime(runtime)
    records, _, _, dataset = load_package(archive, 'validation', 'real-ner')
    require(dataset['package_sha256'] == identity['package_sha256'], 'Не совпадает SHA-256 манифеста данных')
    session_ids = {row['session_id'] for row in records}
    require(session_ids == set(identity['ids']), 'Не совпадают сессии архива и отчёта')
    results = checked_results(run, saved, session_ids)
    calculated = runner.report(dict(identity=identity, results=results), records, package_metrics=match_metrics)
    require(calculated['models'] == saved['models'] and
            calculated['common_completed_sessions'] == saved['common_completed_sessions'],
            'Пересчитанные метрики не совпали с итоговой сводкой')
    eligible = {model: rows for model, rows in results.items() if calculated['models'][model]['valid_assignments']}
    require(eligible, 'В прогоне нет валидных назначений')
    common = runner.report(dict(identity=identity, results=eligible), records, package_metrics=match_metrics)
    models = {model: summarize_model(row, common['models'].get(model, {}), results[model])
              for model, row in calculated['models'].items()}
    return dict(common_all=len(calculated['common_completed_sessions']),
                common_with_assignments=len(common['common_completed_sessions']), models=models,
                rubles=round(sum(row['rubles'] for row in models.values()), 6),
                gigachat_alert_examples=alert_examples(records, results[GIGACHAT]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--runtime', type=Path, default=runner.ROOT / 'data/caila-linker-runtime-55f7722')
    args = parser.parse_args()
    try:
        report = summarize(args.archive, args.run, args.runtime.resolve())
    except (OSError, ValueError, KeyError) as error:
        parser.exit(2, f'Проблема пересчёта: {error}\n')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
