# Генератор HTTP-нагрузки Docker-сервиса

Инструмент: `tools/run_docker_load.py`. Отчёты сохраняются в `runs/`; каталог
уже исключён из Git. В отчёт не попадают текст сообщений и session ID.

## Быстрый запуск

Для самого сервиса:

```powershell
python -X utf8 tools/run_docker_load.py --compose-up --profile mixed --concurrency 8 --repetitions 10 --warmup-requests 20 --compose-down
```

Для существующего сервиса:

```powershell
python -X utf8 tools/run_docker_load.py --base-url http://127.0.0.1:8000 --profile short --concurrency 16 --rps 20 --duration 60 --warmup-requests 50
```

Доступны профильные настройки `short`, `long`, `mixed`, `multi_owner` из
`configs/load-profiles.json`. Датасет по умолчанию — синтетический
`data/gold_set/session-alerts-v1/sessions.json` или фактический каталог
`data/session-alerts-v1/sessions.json`, если он подготовлен по data README.

## Что измеряется

- Клиентский round-trip для каждого HTTP-запроса `/v1/analyze`.
- Стадии из `Server-Timing`: `ner`, `regexp`, `normalization`, `linker`, `risk`,
  `analysis`, а для Gemma — `linker_wait` и `linker_external`.
- p50/p95/p99, максимум, среднее и число наблюдений.
- Throughput успешных запросов и фактическое число сессий/запросов.
- HTTP-коды, таймауты, сетевые ошибки и перегрузка 503.

При объединённом regex+NER `regexp` и все его ненулевые значения трактуются
только как метрика из заголовка. Отдельного замера regexp для объединённого
адаптера нет: он уже входит в `ner`.

## Матрицы режимов

Сравнивать сопоставимые режимы:

```powershell
# Bypass без внешнего линкера
$env:PII_LINKER_MODE='bypass'
python -X utf8 tools/run_docker_load.py --compose-up --profile mixed --concurrency 8 --repetitions 20 --compose-down

# Настоящий линкер Gemma
$env:PII_LINKER_MODE='gemma'
python -X utf8 tools/run_docker_load.py --compose-up --profile mixed --concurrency 4 --repetitions 20 --compose-down
```

Настройки Compose и режимы фиксируются в отчёте вместе с commit, dirty-state,
командой запуска и характеристиками хоста и Docker. Внешняя длительность Gemma
должна анализироваться отдельно по `linker_wait` и `linker_external`; сетевые
очереди не подменяют замер всего round-trip.

## Порядок и отказоустойчивость

Внутри одной сессии сообщения отправляются последовательно с нарастающими
`message_id`, `state_version` берётся из предыдущего ответа. Конкурентно работают
разные сессии. Точные повторы не создаются самим нагрузочным прогоном: для проверки
CAS отдельный сценарий должен повторить тот же payload с тем же epoch и версией.
Коды 409, 410, 413, 502, 503 сохраняются отдельно и не исключаются из отчёта.
