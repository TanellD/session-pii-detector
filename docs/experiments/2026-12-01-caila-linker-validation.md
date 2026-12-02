# Эксперимент. Валидация линкеров Caila

- Дата / автор — 2026-11-30 — 2026-12-01, @vladimirtimosenko.
- Связано с [задачей #50](https://github.com/TanellD/session-pii-detector/issues/50) и [корпусом #33](https://github.com/TanellD/session-pii-detector/issues/33).
- Гипотеза — одна из моделей с меньшим общим числом параметров сохранит качество назначения владельцев при одинаковом входе.

## Настройка

- Данные — синтетический `session-alerts-v2`, редакция `annotation-mvp-v2-review46`. Архив читается напрямую, SHA-256 сверяется с манифестом.
- Конфиг — эталонные спаны, текущее сообщение, окно трёх предыдущих сообщений и факты из собственных ответов модели. Промпт, сериализация и проверка `assignments` взяты из Gemma-линкера. Коммит runtime — `55f77227d6e88e23237df364f0d81d41d265840d`. Отпечатки конфигурации, оценщика и данных сохраняются в отчёте.
- Оборудование — локальный Python 3.10+ с Pydantic 2 и `curl` на macOS или Linux, инференс через общий OpenAI-совместимый маршрут Caila. [Маршрут и формат авторизации](../insights/2026-11-30-caila-model-routing.md).

Команды выполняются из корня репозитория. В `.env` задаётся `CAILA_API_KEY`. Укажите путь к архиву v2, полученному отдельно от репозитория. Снимок runtime фиксирует версию контракта, использованную для прогона.

```sh
mkdir -p data/caila-linker-runtime-55f7722
git archive 55f77227d6e88e23237df364f0d81d41d265840d \
  src/session_pii tools benchmarks/adapter benchmarks/pii_smoke configs \
  | tar -xf - -C data/caila-linker-runtime-55f7722
```

Проверка доступности локальных данных и запуск через API:

```sh
archive="data/session-alerts-v2-corpus.zip"
python3 tools/validate_caila_linkers.py --archive "$archive" --dry-run
python3 -u tools/validate_caila_linkers.py --archive "$archive"
```

По умолчанию выбирается `development`. Для короткой проверки используйте `--limit 1 --output data/caila-linker-smoke`. Для продолжения повторите исходную команду с `--resume`. Завершённые сессии сохраняются после каждой обработки. Если процесс прерван посередине сессии, её запросы при продолжении повторятся.

1 декабря обработана контрольная часть с тем же конфигом. Для неё результаты каждой модели записываются отдельно. Общая сводка повторно использует сохранённый `development` и пересчитывает метрики по обеим частям корпуса:

```sh
archive="data/session-alerts-v2-corpus.zip"
for model in google/gemma-4-26b-a4b-it qwen/qwen3.8-27b meta/muse-glimmer-30b openai/gpt-oss-20b gigachat-3-10b; do
  tag=$(printf '%s' "$model" | sed 's@/@--@g')
  python3 -u tools/validate_caila_linkers.py --archive "$archive" --split test --response-format schema \
    --model "$model" --output "data/caila-linker-test/$tag"
done
python3 tools/summarize_caila_v2.py --archive "$archive"
```

Во всех запросах по умолчанию используется `response_format=json_schema` и штатная валидация `assignments`. Для диагностики можно передать `--response-format prompt` с отдельным каталогом `--output`. В этом режиме схема JSON входит в инструкцию. [Документация API Caila](https://docs.caila.io/hub/api/openai-api/).

## Результаты

- `--dry-run` показал 11 сессий и до 105 вызовов для `development`, 12 сессий и до 125 вызовов для `test`. Для второй части повторите ту же команду с `--split test`.
- Локальная проверка с имитацией ответов подтвердила проход по архиву, запись результатов, обработку недоступной модели и продолжение с контрольной точки.
- Первый живой запуск через старый клиент вернул HTTP 403 на первой сессии для всех моделей. Эти диагностические результаты сохранены в `data/caila-linker-validation/summary.json`.
- Публичный каталог без ключа и пробные запросы к двум опубликованным маршрутам API из рабочего окружения тоже вернули HTTP 403. Источник отказа не установлен.
- Общий маршрут с прямым `Authorization` принял запросы к пяти моделям. В диагностическом режиме `prompt` Gemma возвращала Markdown-обёртку, которую штатный парсер отклонял. Диагностика остановлена после подтверждения причины. Все модели приняли вызов с `response_format=json_schema`, поэтому этот режим выбран для основного сравнения. Проверку формата можно повторить с `--limit 1` и разными `--output`.

### Development

| Модель | Завершено сессий | Валидные ответы | Pairwise F1 на завершённых сессиях |
| --- | ---: | ---: | ---: |
| Gemma 4 26B | 6 / 11 | 8 / 13 | 0,667 |
| Qwen 3.8 27B | 1 / 11 | 0 / 10 | — |
| Muse Glimmer 30B | 11 / 11 | 21 / 21 | 0,955 |
| GPT-OSS 20B | 11 / 11 | 21 / 21 | 0,722 |
| GigaChat 3 Lightning | 10 / 11 | 19 / 20 | 0,333 |

```sh
jq -r '.models | to_entries[] | [.key, .value.completed, .value.selected, .value.valid_assignments, .value.responses_received, .value.pairwise_completed.f1] | @tsv' data/caila-linker-validation-schema/summary.json
jq '.common_completed_sessions' data/caila-linker-validation-schema/summary.json
```

### Development и test вместе

| Модель | Завершено всего | Валидные ответы | Pairwise F1 всего | Завершено на test | Pairwise F1 на test |
| --- | ---: | ---: | ---: | ---: | ---: |
| Gemma 4 26B | 16 / 23 | 28 / 35 | 0,809 | 10 / 12 | 0,842 |
| Qwen 3.8 27B | 3 / 23 | 0 / 20 | — | 2 / 12 | — |
| Muse Glimmer 30B | 23 / 23 | 46 / 46 | 0,957 | 12 / 12 | 0,958 |
| GPT-OSS 20B | 23 / 23 | 46 / 46 | 0,800 | 12 / 12 | 0,864 |
| GigaChat 3 Lightning | 21 / 23 | 41 / 43 | 0,429 | 11 / 12 | 0,500 |

```sh
jq -r '. as $r | .models | to_entries[] | [$r.splits.test.models[.key] as $t | .key, .value.completed, .value.selected, .value.valid_assignments, .value.responses_received, .value.pairwise_completed.f1, $t.completed, $t.selected, $t.pairwise_completed.f1] | @tsv' data/caila-linker-v2-full/summary.json
jq '.common_completed_sessions' data/caila-linker-v2-full/summary.json
```

F1 в таблицах рассчитан по завершённым сессиям каждой модели. Muse Glimmer и GPT-OSS завершили весь набор, их результаты по `test` и всему v2 сравнимы напрямую. Общие для всех пяти моделей сессии прошли без вызова линкера и не дают пар для общего F1.

## Анализ ошибок

Скрипт сразу печатает модель, сессию и безопасное описание ошибки. `summary.json` показывает покрытие, ошибки, долю ответов, прошедших контракт `assignments`, и медиану задержки таких ответов. Pairwise precision, recall и F1 считаются на завершённых сессиях каждой модели и отдельно на общем для моделей подмножестве. Метрики используют финальное состояние сессии и исключают спаны с неизвестным эталонным владельцем. Единственная общая сессия в этом запуске не содержит кандидатов и не образует пар для сравнения всех моделей. [Правила метрик](https://github.com/TanellD/session-pii-detector/blob/55f77227d6e88e23237df364f0d81d41d265840d/docs/kb/metrics.md#6-принадлежность-атрибутов-людям).

## Вывод и следующий шаг

Вложенный корпус содержит разметку атрибутов и владельцев. Меток первого алерта в архиве нет, поэтому измеряется назначение владельцев на одинаковых спанах. Общий отчёт по двум частям корпуса сохраняется в `data/caila-linker-v2-full/summary.json`. Результат `development` отдельно находится в `data/caila-linker-validation-schema/summary.json`.

Те же пять моделей дополнительно оценены на сохранённых кандидатах regex + GLiNER v2 с метками первого алерта. [Отчёт прогона на validation большого корпуса](2026-12-01-caila-long-benchmark-results.md).
