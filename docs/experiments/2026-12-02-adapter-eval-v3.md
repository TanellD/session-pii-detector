# Оценка качества адаптера на session-alerts-v3

- Дата: 2026-12-02.
- Автор: Олеся.
- Связано: [историческая оценка v1](2026-11-21-adapter-improvements.md), `benchmarks/eval_gold.py`.
- JSON-артефакты: `runs/gold-eval/session-alerts-v3-*.json` (вне Git).

## Данные и конфигурация

- Корпус: `session-alerts-v3`, schema `annotation-mvp-v2`, taxonomy `mvp-name-parts-person-age-v2`; 24 синтетические сессии, 61 сообщение, development/test по 12 сессий. После фильтрации unmapped/out-of-scope типов: 30 mapped gold-упоминаний в development, 25 в test, 55 всего. SHA-256 `sessions.json`: `cf3c7a30b9ba94365e11b180447ccdc253bd5a24c14c3203e1ec95fa290210c5`; SHA-256 manifest: `861c9841a15c0fe5ff72f02643e11aae21724e7b6a255ba47dc0df104553e4d7`.
- Правила адаптера: `pii_smoke_rules-v3`. GLiNER: `urchade/gliner_multi-v2.1`, revision `443d26d654e0324125a96bebd8e796c14ff2efe6`; backbone `microsoft/mdeberta-v3-base`, revision `a0484667b22365f84929a935b5e50a51f71f159d`; threshold 0.5, 2 threads, config SHA-256 `e1f5ad2d61f7d6aa7ba30d6d099ef15eaaaef1177cb3f599b82d30ee08407887`. Подготовленный локальный checkpoint находится в `outputs/task12-prepared-model/` (вне Git).
- Код: commit `801333b9997e6ebf349676e32213e7fa2400cfab`. JSON-отчёты сохраняют метрики, но не provenance; при воспроизведении фиксировать commit и локальное состояние модели/config.

## Метрики извлечения

Exact требует совпадения сообщения, типа и границ span. Type-aware требует совпадения сообщения и границ; тип может различаться. Это micro-метрики по mapped-типам согласно `docs/kb/metrics.md`.

| Режим | Split | Порог | Exact TP/FP/FN | Exact P/R/F2 | Type-aware TP/FP/FN | Type-aware P/R/F2 |
|---|---|---:|---:|---:|---:|---:|
| Regex-only | development | — | 15/0/15 | 1.000/0.500/0.556 | 15/0/15 | 1.000/0.500/0.556 |
| Regex-only | test | — | 13/0/12 | 1.000/0.520/0.575 | 13/0/12 | 1.000/0.520/0.575 |
| Regex-only | all | — | 28/0/27 | 1.000/0.509/0.565 | 28/0/27 | 1.000/0.509/0.565 |
| GLiNER + rules | development | 0.5 | 22/11/8 | 0.667/0.733/0.719 | 24/9/6 | 0.727/0.800/0.784 |
| GLiNER + rules | development | 0.6 | 20/9/10 | 0.690/0.667/0.671 | 22/7/8 | 0.759/0.733/0.738 |
| GLiNER + rules | development | 0.7 | 20/8/10 | 0.714/0.667/0.676 | 22/6/8 | 0.786/0.733/0.743 |
| GLiNER + rules | test | 0.5 | 20/8/5 | 0.714/0.800/0.781 | 21/7/4 | 0.750/0.840/0.820 |
| GLiNER + rules | all | 0.5 | 42/19/13 | 0.689/0.764/0.747 | 45/16/10 | 0.738/0.818/0.801 |

Порог 0.5 выбран по максимальному exact F2 на development: 0.719 против 0.671 при 0.6 и 0.676 при 0.7. Test не использовался для выбора порога. Строка `all` объединяет development и test и приводится только как общая описательная сводка.

## Latency адаптера

Измерено последовательное extraction одного сообщения после одного прогрева; загрузка модели исключена. В development — 31 сообщение × 3 повтора = 93 наблюдения.

| Режим | N | p50, ms | p95, ms | max, ms |
|---|---:|---:|---:|---:|
| Regex-only | 93 | 0.057 | 0.107 | 0.143 |
| GLiNER + rules, threshold 0.5 | 93 | 499.121 | 611.293 | 3811.576 |

Это latency адаптера, не полного сервиса: нет конкурентной нагрузки, сетевого времени, очереди HTTP, хранения состояния и линковки сессии. p95 рассчитывается nearest-rank; формальный latency-budget не согласован.

## Воспроизведение

Из корня репозитория в PowerShell. Датасет и checkpoint должны быть доступны локально; JSON сохраняются в игнорируемом Git каталоге `runs/`.

```powershell
$env:PYTHONUTF8='1'
foreach ($t in 0.5, 0.6, 0.7) {
  .\.venv-task12-locked\Scripts\python.exe -m benchmarks.eval_gold --gold data/session-alerts-v3/sessions.json --split development --with-model --threshold $t --output "runs/gold-eval/session-alerts-v3-dev-model-t$t.json"
  if ($LASTEXITCODE -ne 0) { throw "Development threshold run failed: $t" }
}
foreach ($split in @('development','test','all')) {
  .\.venv-task12-locked\Scripts\python.exe -m benchmarks.eval_gold --gold data/session-alerts-v3/sessions.json --split $split --output "runs/gold-eval/session-alerts-v3-regex-$split.json"
  if ($LASTEXITCODE -ne 0) { throw "Regex run failed: $split" }
}
\.venv-task12-locked\Scripts\python.exe -m benchmarks.eval_gold --gold data/session-alerts-v3/sessions.json --split test --with-model --threshold 0.5 --output runs/gold-eval/session-alerts-v3-test-model-t0.5.json
if ($LASTEXITCODE -ne 0) { throw 'Model test run failed' }
\.venv-task12-locked\Scripts\python.exe -m benchmarks.eval_gold --gold data/session-alerts-v3/sessions.json --split all --with-model --threshold 0.5 --output runs/gold-eval/session-alerts-v3-all-model-t0.5.json
if ($LASTEXITCODE -ne 0) { throw 'Model all run failed' }
\.venv-task12-locked\Scripts\python.exe -m benchmarks.eval_gold --gold data/session-alerts-v3/sessions.json --split development --with-model --threshold 0.5 --measure-latency --latency-repeats 3 --output runs/gold-eval/session-alerts-v3-dev-model-t0.5-latency.json
if ($LASTEXITCODE -ne 0) { throw 'Model latency run failed' }
\.venv-task12-locked\Scripts\python.exe -m benchmarks.eval_gold --gold data/session-alerts-v3/sessions.json --split development --measure-latency --latency-repeats 3 --output runs/gold-eval/session-alerts-v3-dev-regex-latency.json
if ($LASTEXITCODE -ne 0) { throw 'Regex latency run failed' }
```

## Ограничения

Корпус небольшой и синтетический; его авторская разметка имеет статус `author_checked_pending_independent_review` согласно `docs/data/session-alerts-pilot.md`. Результат не является production-quality оценкой и может измениться после независимого ревью. Здесь оценивается только извлечение; `F2-session`, `F2-timely`, offset и FP0 не выводятся из этих extraction-метрик и требуют отдельного протокола и подходящих полей.
