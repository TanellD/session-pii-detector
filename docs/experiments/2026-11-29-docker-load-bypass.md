# Отчёт о Docker-нагрузке в bypass-режиме

- Дата: 2026-11-29.
- Автор: Олеся.
- Issue / гипотеза: проверить латенси и устойчивость реального Docker Compose runtime при regex/bypass-конфигурации и получить воспроизводимый baseline конкурентной нагрузки.
- Исходный отчёт запуска: локальный файл `runs/docker-bypass/2026-11-29-docker-bypass-report.md` (локальный артефакт, не входит в чистый checkout; параметры и результаты приведены ниже).

## Настройка

- Данные: синтетические профили генератора нагрузки `short`, `mixed` и `long`; для `long` использована синтетическая сессия из восьми сообщений из-за отсутствия подходящих сессий в датасете.
- Детектор: `regex`, адаптер: `v2`, линкер: `bypass`, политика риска: `runtime-risk-v2`.
- Commit: `357b7959e1a4a757ea78f823c52cd36c98442c7f`.
- Ветка: `olesia/pii-project1`.
- Состояние: рабочее дерево содержит только изменения генератора и отчётных инструментов.
- Сервис: реальный Docker Compose контейнер на `127.0.0.1:8020`.
- Docker: Docker Desktop `4.100.1`, Docker Engine `29.9.3`.
- Настройки: `PII_MAX_INFLIGHT=32` в основных прогонах, `PII_TORCH_THREADS=2`, `PII_LOG_SAMPLE_RATE=1`.
- Хост: HUAWEI NBLK-WAX9X, AMD Ryzen 5 3500U, 4 физических / 8 логических ядер, 7448633344 bytes RAM (~6.94 GiB).
- Ограничение Docker Desktop: memory limit 3.3 GiB.
- Финальный контейнер: CPU 0.21%, память 39.73 MiB / 3.3 GiB, PIDs 2.

## Команды прогона

Все числа воспроизводятся этим набором команд из корня репозитория:

```powershell
$docker='C:\Users\Olesia\AppData\Local\Programs\DockerDesktop\resources\bin\docker.exe'
$env:PII_HOST_PORT='8020'
$env:PII_LINKER_MODE='bypass'
$env:PII_DETECTOR_MODE='regex'
$env:PII_ADAPTER_REVISION='v2'
$env:PII_MAX_INFLIGHT='32'
$env:PII_LOG_SAMPLE_RATE='1'
& $docker compose -p pii-load-bypass -f compose.yaml up --build -d --wait --wait-timeout 240

python -X utf8 tools\run_docker_load.py --base-url http://127.0.0.1:8020 --profile short --concurrency 1 --repetitions 2 --warmup-requests 30 --timeout 30 --seed 20261129 --output runs/docker-bypass
python -X utf8 tools\run_docker_load.py --base-url http://127.0.0.1:8020 --profile mixed --concurrency 4 --repetitions 2 --warmup-requests 30 --timeout 30 --seed 20261129 --output runs/docker-bypass
python -X utf8 tools\run_docker_load.py --base-url http://127.0.0.1:8020 --profile mixed --concurrency 8 --repetitions 2 --warmup-requests 30 --timeout 30 --seed 20261129 --output runs/docker-bypass
python -X utf8 tools\run_docker_load.py --base-url http://127.0.0.1:8020 --profile long --concurrency 4 --repetitions 1 --warmup-requests 30 --timeout 30 --seed 20261129 --output runs/docker-bypass
```

Артефакты JSON находятся вне Git в каталогах:

- `runs/docker-bypass/2026-11-29T13-25-26Z-short/report.json`;
- `runs/docker-bypass/2026-11-29T13-25-35Z-mixed/report.json`;
- `runs/docker-bypass/2026-11-29T13-26-22Z-mixed/report.json`;
- `runs/docker-bypass/2026-11-29T13-26-40Z-long/report.json`;
- overload-прогон: `runs/docker-bypass-overload/2026-11-29T13-27-10Z-mixed/report.json`.

## Результаты baseline

Все значения в миллисекундах, кроме пропускной способности.

| Профиль | Конкурентность | Observations | Round-trip p95 | Round-trip p99 | max | Throughput, req/s |
|---|---:|---:|---:|---:|---:|---:|
| short | 1 | 92 | 18.283 | 27.932 | 29.189 | 77.866 |
| mixed | 4 | 92 | 35.473 | 45.770 | 50.644 | 119.443 |
| mixed | 8 | 92 | 118.235 | 123.523 | 135.046 | 107.010 |
| long, синтетический 8 сообщений | 4 | 128 | 45.310 | 64.728 | 74.918 | 123.744 |

### p95/p99 стадий

#### Short, конкурентность 1

| Стадия | p95 | p99 | max |
|---|---:|---:|---:|
| analysis | 2.217 | 2.405 | 2.499 |
| linker/bypass | 0.390 | 0.484 | 0.769 |
| ner | 0.697 | 1.139 | 1.410 |
| normalization | 0.095 | 0.311 | 0.548 |
| regexp | 0.010 | 0.026 | 0.028 |
| risk | 0.177 | 0.410 | 0.476 |

#### Mixed, конкурентность 4

| Стадия | p95 | p99 | max |
|---|---:|---:|---:|
| analysis | 3.678 | 4.786 | 5.541 |
| linker/bypass | 2.815 | 3.947 | 5.024 |
| ner | 0.463 | 0.617 | 0.685 |
| normalization | 0.087 | 0.101 | 0.109 |
| regexp | 0.007 | 0.046 | 0.047 |
| risk | 0.132 | 0.492 | 0.571 |

#### Mixed, конкурентность 8

| Стадия | p95 | p99 | max |
|---|---:|---:|---:|
| analysis | 11.947 | 15.230 | 15.548 |
| linker/bypass | 11.048 | 13.484 | 13.610 |
| ner | 0.534 | 0.650 | 0.708 |
| normalization | 0.088 | 0.147 | 0.208 |
| regexp | 0.008 | 0.033 | 0.078 |
| risk | 0.152 | 0.415 | 0.527 |

#### Long, конкурентность 4

| Стадия | p95 | p99 | max |
|---|---:|---:|---:|
| analysis | 5.981 | 6.803 | 7.090 |
| linker/bypass | 4.501 | 5.985 | 6.177 |
| ner | 0.605 | 0.805 | 0.879 |
| normalization | 0.091 | 0.153 | 0.174 |
| regexp | 0.013 | 0.048 | 0.082 |
| risk | 0.152 | 0.179 | 0.324 |

## Ошибки и перегрузка

Основные прогоны:

- HTTP 200: 92/92 в каждом из short/mixed-прогонов; 128/128 в long-прогоне.
- Таймауты: 0.
- Сетевые ошибки: 0.
- Ответов 502/409/410/413: 0.

Отдельный overload-прогон:

- Конфигурация: `PII_MAX_INFLIGHT=1`, клиентская конкурентность 32.
- HTTP 200: 3.
- HTTP 503: 42.
- HTTP 409: 1.
- Таймауты: 0.
- Round-trip по всем 46 HTTP-ответам: p95 48.207 ms, p99 101.611 ms.
- Среди успешных ответов: p95 128.442 ms, p99 139.061 ms, max 141.716 ms.
- Throughput успешных запросов: 12.523 req/s.

## Нюансы методики

- В объединённом адаптере `regex` входит в `ner`; ненулевые значения `regexp` из `Server-Timing` не являются отдельным независимым замером.
- `bypass` не выполняет настоящий линкер: владелец не передаётся, а полнота анализа остаётся неполной.
- Внешний линкер Gemma и его очередь не включены в отчёт; для них нужны `RADEON_API_KEY` и запуск режима `gemma`.
- Round-trip измеряет HTTP-клиентский запрос. Стадии взяты из `Server-Timing` успешных ответов.
- Реальные ПДн отсутствуют. Датасет и JSON-артефакты находятся вне Git в каталоге `runs/`.

## Анализ ошибок

Характерный сбой не проявился в основных прогонов: все запросы завершились HTTP 200. Overload-прогон подтверждает иной сценарий: лимит inflight создаёт очередь и 503 при одновременном доступе 32 клиентов. Один запрос получил 409 из-за конфликта состояния сессии при конкурентном сценарии.

Качество владельцев не оценивается в этом прогоне, поскольку bypass не выполняет линковку. Внешние ошибки Gemma не измерены.

## Вывод и следующий шаг

Baseline показывает отсутствие таймаутов и HTTP-сбоев при заполненной пропускной способности на конкурентностях 1, 4 и 8 в bypass-конфигурации. При смешанной нагрузке с 8 конкурентными сессиями round-trip p95 вырос до 118.235 ms, а p99 до 123.523 ms; основным внутренним вкладом стало значение `analysis/linker/bypass`, а не NER и risk.

Следующий шаг — сопоставимый прогон режима Gemma на том же хосте и с теми же профилями, затем сравнение полного round-trip и `linker_wait/linker_external`. Отдельно нужно согласовать численный latency-budget и проверить перегрузку с более реалистичным интервалом поступления запросов.
