# Эксперимент. Подготовка прогона Caila на большом корпусе

- Дата / автор — 2026-12-01, @vladimirtimosenko.
- Задача — [#50](https://github.com/TanellD/session-pii-detector/issues/50).
- Гипотеза — одинаковый сохранённый выход NER, окно контекста и фиксированная политика риска позволяют сопоставить кандидатов с историческим прогоном Gemma.

## Настройка

- Данные — `cheap-linker-benchmark-v1-2026-11-26.zip` на основе синтетического `session-benchmark-2400-v5`. По умолчанию используется `validation` и `real-ner`.
- Детектор — замороженные кандидаты regex + GLiNER v2. Штатный `Pipeline` выполняет валидацию и нормализацию, передаёт линкеру до трёх предыдущих сообщений и факты из его собственных предсказаний. Политика риска — `baseline-policy.json` из архива.
- Runtime — `55f77227d6e88e23237df364f0d81d41d265840d`. Пять моделей, `response_format=json_schema`, исходный маршрут Caila и чтение ключа совпадают с [прогоном session-alerts-v2](2026-12-01-caila-linker-validation.md).
- Оборудование — локальный Python с Pydantic 2 и NumPy, `curl` и подготовленный runtime на macOS или Linux. Модельный инференс выполняется у Caila.

Проверка и запуск из корня репозитория:

```sh
archive=data/Dataset_long/cheap-linker-benchmark-v1-2026-11-26.zip
python3 tools/validate_caila_linkers.py --archive "$archive" --dry-run
python3 -u tools/validate_caila_linkers.py --archive "$archive"
```

Планирование выполняет тот же пайплайн с локальными имитированными ответами. Для контрольной части добавьте `--split test`, для проверки на эталонной экстракции — `--mode gold`. `--limit` ограничивает число сессий, `--model` выбирает модель. Для параллельных запусков по отдельным моделям задайте уникальный `--output` каждому процессу. При одновременных вызовах учитывайте ограничения аккаунта Caila.

Результат по умолчанию сохраняется в `data/caila-cheap-linker-validation-real-ner/summary.json`. В нём есть покрытие, ошибки, pairwise на точно совпавших по типу и границам спанах, экстракция, алерты и время вызовов. `--resume` сохраняет завершённые сессии и зафиксированные ошибки пайплайна или ответа модели. При временной сетевой ошибке выполняется ограниченный повтор, а незавершённую сессию с такой ошибкой можно повторить через `--resume`.

## Результаты предварительной проверки

`validation` содержит **480 сессий**. В режиме `real-ner` локальный проход дал **1 214 плановых запросов на модель** и **6 070 на пять моделей**. До вызова линкера дошла **421 сессия**, локальная нормализация остановила **14** сессий. Команда `--dry-run` выше воспроизводит эти числа без API. Для `test` и `train` она выводит соответственно **1 425** и **3 775** запросов на модель с `--split test` и `--split train`.

Оценка умножает количество запросов на среднее время ответивших вызовов из сохранённых checkpoints `session-alerts-v2`, включая ответы, которые не прошли контракт. Без учёта повторов, ограничений API и изменения времени генерации на длинных входах получается **около 7 часов** последовательно или **3 часов 20 минут** с тремя параллельными процессами, если начать с самых долгих моделей.

| Модель | Среднее время запроса | План на validation |
| --- | ---: | ---: |
| Gemma 4 26B | 3,22 с | 1 ч 05 мин |
| Qwen 3.8 27B | 4,54 с | 1 ч 32 мин |
| Muse Glimmer 30B | 9,78 с | 3 ч 18 мин |
| GPT-OSS 20B | 2,39 с | 48 мин |
| GigaChat 3 Lightning | 0,97 с | 20 мин |

Пересчёт по сохранённым задержкам и локальному плану:

```sh
python3 - <<'PY'
import json
from pathlib import Path
from statistics import mean
from subprocess import check_output

archive = 'data/Dataset_long/cheap-linker-benchmark-v1-2026-11-26.zip'
plan = json.loads(check_output(['python3', 'tools/validate_caila_linkers.py', '--archive', archive, '--dry-run']))
dev = json.loads(Path('data/caila-linker-validation-schema/checkpoint.json').read_text())['results']
hours = []
for model, prior in dev.items():
    tag = model.replace('/', '--')
    test = json.loads((Path('data/caila-linker-test') / tag / 'checkpoint.json').read_text())['results'][model]
    calls = [c['seconds'] for row in (prior | test).values() for c in row['calls'] if c['response_received']]
    seconds = mean(calls)
    hours.append(seconds * plan['requests_per_model'] / 3600)
    print(model, f'{seconds:.2f} с', f'{hours[-1]:.2f} ч')
workers = [0.0] * 3
for duration in sorted(hours, reverse=True):
    workers[workers.index(min(workers))] += duration
print(f'Последовательно: {sum(hours):.2f} ч. Три процесса: {max(workers):.2f} ч.')
PY
```

## Анализ ошибок

Опубликованные показатели Gemma 31B получены по успешным сессиям исторического запуска. Архив использует тот же `validation` и сохранённый NER, но в его локальном проходе на одно пересечение типов больше, чем указано в исторической сводке. Сравнение алертов также требует одинаковой политики риска. [Историческая сводка Gemma](https://github.com/TanellD/session-pii-detector/blob/55f77227d6e88e23237df364f0d81d41d265840d/docs/experiments/2026-11-26-gemma-metrics-summary.md).

## Вывод и следующий шаг

Архив обрабатывается локально без распаковки исполняемых файлов. Проверены чтение данных, фильтрация кандидатов, сохранение метрик и возобновление с имитированными ответами, включая временный HTTP 503. Фактическое время, покрытие и расход приведены в [отчёте полного прогона](2026-12-01-caila-long-benchmark-results.md).
