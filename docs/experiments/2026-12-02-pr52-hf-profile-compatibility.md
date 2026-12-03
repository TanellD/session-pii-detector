# Проверка совместимости профилей PR52 с опубликованным HF test

Продолжение: [фактическая нагрузка на HF test](2026-12-02-hf-gliner-stress.md).
Ниже сохранены результаты предшествующей проверки совместимости без HTTP-нагрузки.

- Дата / автор: 2026-12-02, команда проекта.
- Запрос: проверить PR Олеси и Вовы на соответствие общему датасету и рекомендациям.
- Гипотеза: генератор Олеси может использовать общий benchmark без синтетического fallback, хотя опубликованные прогоны сделаны на другом корпусе.

## Настройка

- Генератор: PR52@`7ee0a9f5e0738d7fc33544d3b6605ee865072c03`.
- Данные: `session-benchmark-2400-v5`, HF v0.1, локальный канонический `original/test/gold.json` из проверенного выпуска.
- Среда: Windows, Python; только выбор профилей, без Docker, модели и HTTP-нагрузки.
- Исходники считываются через git show с фиксированного коммита и сохраняются вне Git.
- Критерий: исходные сессии удовлетворяют условиям профилей; select_documents не подменяет их сгенерированными сессиями.

## Команда

Из корня репозитория с локальным выпуском HF и полученным коммитом PR:

```powershell
@'
import importlib.util, json, subprocess
from collections import Counter
from pathlib import Path
commit = '7ee0a9f5e0738d7fc33544d3b6605ee865072c03'
out = Path('outputs/review-team-2026-12-02/pr52')
for name in ('tools/run_docker_load.py', 'configs/load-profiles.json', 'tests/test_docker_load_generator.py'):
    target = out/name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(subprocess.run(['git','show',commit+':'+name],capture_output=True,check=True).stdout)
spec = importlib.util.spec_from_file_location('review_load',out/'tools/run_docker_load.py')
load = importlib.util.module_from_spec(spec)
spec.loader.exec_module(load)
profiles = json.loads((out/'configs/load-profiles.json').read_text(encoding='utf-8'))['profiles']
docs = json.loads(Path('data/releases/session-benchmark-2400-v5-hf-corrected/original/test/gold.json').read_text(encoding='utf-8'))
print('lengths', dict(sorted(Counter(len(d['messages']) for d in docs).items())))
for name, profile in profiles.items():
    matched = [d for d in docs if load.profile_matches(d,profile)]
    selected = load.select_documents(docs,profile,20261202)
    print(name, 'matched',len(matched),'selected',len(selected),
          'lengths',dict(sorted(Counter(len(d['messages']) for d in selected).items())),
          'fallback',not bool(matched))
'@ | python -X utf8 -
python -X utf8 -m unittest discover -s outputs/review-team-2026-12-02/pr52/tests -p test_docker_load_generator.py -v
```

## Результат

Все числа воспроизводятся командой выше.

| Профиль | Отобрано исходных HF test-сессий | Сообщений в сессии | Fallback |
|---|---:|---|---|
| short | 137 | 2–3 | Нет |
| mixed | 480 | 2–8 | Нет |
| long | 240 | 6–8 | Нет |
| multi_owner | 240 | 2–8 | Нет |

Все 11 тестов генератора прошли, включая непрерывную подачу до deadline,
разделение окна и хвоста, отдельный успешный прогрев и порядок сообщений/версий.

## Вывод

Генератор совместим с нашим test в исходном HF-формате `original/test/gold.json`.
Нагрузочный замер на этом наборе ещё не выполнен: числа latency из PR52 относятся
к `session-alerts-v3` и синтетической замене long. Переносимость генератора не
доказывает переносимость измеренного RPS или задержки.

У PR52 остаётся воспроизводимая без данных неоднозначность отчёта: mixed при
настройках без фильтра по длине/людям выбирает весь входной корпус, тогда как
описание матрицы говорит об отборе 23 сессий из 24. Требуется сверка исходного JSON
и фактической конфигурации; одними тестами методики это не разрешается.

## Дополнительная проверка PR53

Проверен `caila_linker_benchmark.load_package` из PR53@`89fb5bd1a63cf5e4c30d83c6c97c71eb27f62c84`
на локально упакованном каноническом benchmark. Адаптер проверил контрольные суммы
входов, загрузил validation и дал точное равенство gold с опубликованным HF validation.
Контрольные суммы пакета и источники сравниваются в отдельном артефакте ниже.

Команда воспроизведения из корня, Python с зависимостями runtime:

```powershell
@'
import importlib.util, json, subprocess, sys
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
out = Path('outputs/review-team-2026-12-02')
target = out/'pr53/tools/caila_linker_benchmark.py'
target.parent.mkdir(parents=True,exist_ok=True)
target.write_bytes(subprocess.run(['git','show','89fb5bd1a63cf5e4c30d83c6c97c71eb27f62c84:tools/caila_linker_benchmark.py'],capture_output=True,check=True).stdout)
package = Path('outputs/session-adapter-integration/data/experiments/cheap-linker-benchmark-v1-2026-11-26')
archive = out/'common-package-validation-probe.zip'
with ZipFile(archive,'w',ZIP_DEFLATED) as z:
    for name in ('manifest.json','baseline-policy.json','validation/targets/snapshot.json','validation/inputs/sessions.json','validation/inputs/ner.jsonl'):
        z.write(package/name,'benchmark/'+name)
runtime = Path('outputs/pr54-common-linker-results').resolve()
sys.path[:0] = [str(runtime/'src'),str(runtime/'tools'),str(runtime)]
spec = importlib.util.spec_from_file_location('caila_adapter_review',target)
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
records, prepared, policy, identity = adapter.load_package(archive,'validation','real-ner')
canonical = json.loads(Path('data/releases/session-benchmark-2400-v5-hf-corrected/original/validation/gold.json').read_text(encoding='utf-8'))
assert {r['session_id']:r['gold'] for r in records} == {r['session_id']:r for r in canonical}
print(identity, 'sessions',len(records),'canonical HF gold equality: OK')
'@ | ./outputs/session-adapter-integration/.venv-gliner/Scripts/python.exe -X utf8 -
```

Результат: 480 сессий, manifest SHA256
`f7d0ad2d07d9d3e68477c31877c389e549b63982f8e3fdc2057a8729ec9179f6`,
gold равен каноническому. Это подтверждает совместимость адаптера с нашим
пакетом, но не является независимой проверкой фактических checkpoint Вовы:
его API-результаты и исходные артефакты вне Git локально не получены.
