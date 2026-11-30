"""Сводит сохранённые результаты Caila на development и test без вызова моделей."""

import argparse
import json
from pathlib import Path

from validate_caila_linkers import MODELS, ROOT, configure_runtime, load_archive, report, write_json


def load_run(directory):
    return json.loads((directory / 'checkpoint.json').read_text(encoding='utf-8'))


def validate_run(run, reference, split, ids, models):
    expected = dict(reference, split=split, ids=ids, models=list(models))
    if run['identity'] != expected or set(run['results']) != set(models):
        raise ValueError(f'Настройки прогона {split} не совпадают для {", ".join(models)}')
    for model in models:
        if set(run['results'][model]) != set(ids):
            raise ValueError(f'Прогон {split} для {model} ещё не охватывает все сессии')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--development-run', type=Path, default=ROOT / 'data/caila-linker-validation-schema')
    parser.add_argument('--test-runs', type=Path, default=ROOT / 'data/caila-linker-test')
    parser.add_argument('--output', type=Path, default=ROOT / 'data/caila-linker-v2-full/summary.json')
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / 'data'):
        parser.error('Отчёт должен находиться внутри data/')

    dev_docs, digest = load_archive(args.archive, 'development')
    test_docs, _ = load_archive(args.archive, 'test')
    dev_ids = [doc['session_id'] for doc in dev_docs]
    test_ids = [doc['session_id'] for doc in test_docs]
    development = load_run(args.development_run)
    reference = development['identity']
    runtime = configure_runtime(ROOT / 'data/caila-linker-runtime-55f7722')
    if reference['sessions_sha256'] != digest or reference['runtime_sha256'] != runtime:
        raise ValueError('Хеш корпуса или исходников оценщика не совпадает с прогоном')
    validate_run(development, reference, 'development', dev_ids, MODELS)

    test_results = {}
    for model in MODELS:
        test = load_run(args.test_runs / model.replace('/', '--'))
        validate_run(test, reference, 'test', test_ids, (model,))
        test_results[model] = test['results'][model]

    full_results = {model: development['results'][model] | test_results[model] for model in MODELS}
    test_identity = dict(reference, split='test', ids=test_ids)
    full_identity = dict(reference, split='all', ids=dev_ids + test_ids)
    summary = report(dict(identity=full_identity, results=full_results), dev_docs + test_docs)
    summary['splits'] = {
        'development': report(development, dev_docs),
        'test': report(dict(identity=test_identity, results=test_results), test_docs),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    write_json(output, summary)
    print(output)


if __name__ == '__main__':
    main()
