# benchmarks/

Скрипты оценки качества и латенси строго по `docs/kb/metrics.md` (после того как метрики определены). Результаты прогонов — в `runs/` (не в git), сводка — в `docs/experiments/`.

Адаптер реализуется отдельно в `benchmarks/adapter/`. Пакеты `pii_smoke` сохраняют backward-compatible wrapper-модули для существующих команд и тестов.

Команды smoke-проверки адаптера:

```powershell
.\.venv-task12-locked\Scripts\python.exe -m benchmarks.adapter.adapter_check --output runs/adapter-check/regex-only.json
.\.venv-task12-locked\Scripts\python.exe -m benchmarks.adapter.adapter_check --with-model --output runs/adapter-check/with-model.json
```

## Gold evaluation

`eval_gold` сравнивает extraction с набором, переданным через `--gold`; `--split`
принимает `development`, `test` или `all`. Текущая оценка адаптера на
`session-alerts-v3` и её результаты описаны в
[`docs/experiments/2026-12-02-adapter-eval-v3.md`](../docs/experiments/2026-12-02-adapter-eval-v3.md).
Порог подбирается только на development. Явный `--threshold` передаётся GLiNER;
без него используется значение из `benchmarks/pii_smoke/config.json`.

```powershell
.\.venv-task12-locked\Scripts\python.exe -m benchmarks.eval_gold `
	--gold data/session-alerts-v3/sessions.json `
	--split test --with-model --threshold 0.5 `
	--output runs/gold-eval/session-alerts-v3-test-model-t0.5.json
```

Опциональный `--measure-latency --latency-repeats 3` прогревает обработчик на
одном сообщении, затем замеряет per-message extraction; статистика p50/p95/max
добавляется в JSON. Время загрузки модели исключено. Это latency адаптера, не
полный API/service latency и не concurrency-тест. Формулы extraction описаны в
`docs/kb/metrics.md`, границы полного замера — в `docs/kb/latency-budget.md`.
