# Оценка стоимости validation для линкеров Caila

- Дата — 2026-12-01.
- Автор — @vladimirtimosenko.
- Связано с [планом прогона большого корпуса](../experiments/2026-12-01-caila-long-benchmark-preflight.md).

## Что увидели

По токенам предыдущего прогона и плану на `validation` получается около 267 ₽ по ориентировочным ставкам. На Muse Glimmer приходится около 170 ₽, в основном за выходные токены. Альтернативный снимок тарифов даёт около 381 ₽, в основном из-за разницы в цене Qwen.

## Доказательство

Публичный эндпоинт тарифов Caila в момент проверки вернул HTTP 403. Базовые ставки четырёх моделей взяты из снимков Caila на 12 ноября. Для GigaChat использован ориентир Cloud.ru по той же модели. Альтернативный расчёт использует опубликованные разными снимками более ранние ставки. [Gemma](https://llmfinder.ru/m/google/gemma-4-26b-a4b-it/), [Qwen](https://llmfinder.ru/m/qwen/qwen3.8-27b/), [Muse](https://llmfinder.ru/m/meta-llama/muse-glimmer-30b/), [GPT-OSS](https://llmfinder.ru/m/openai/gpt-oss-20b/), [GigaChat в Cloud.ru](https://cloud.ru/products/evolution-ai-factory/catalog-foundation-models), [снимок Caila для чувствительности](https://ai-apishka.ru/provider/caila).

```sh
python3 - <<'PY'
import json
from pathlib import Path
from statistics import mean
from subprocess import check_output

archive = 'data/Dataset_long/cheap-linker-benchmark-v1-2026-11-26.zip'
plan = json.loads(check_output(['python3', 'tools/validate_caila_linkers.py', '--archive', archive, '--dry-run']))
base = [(10.8, 36), (19.7, 141), (36, 144), (2.16, 10.8), (12.2, 12.2)]
alternative = [(7.78, 42.81), (54.48, 389), (38.92, 156), (2.33, 11.7), (12.2, 12.2)]
dev = json.loads(Path('data/caila-linker-validation-schema/checkpoint.json').read_text())['results']
totals = [0.0, 0.0]
for model, prior, prices, other in zip(dev, dev.values(), base, alternative):
    tag = model.replace('/', '--')
    test = json.loads((Path('data/caila-linker-test') / tag / 'checkpoint.json').read_text())['results'][model]
    calls = [c['usage'] for row in (prior | test).values() for c in row['calls'] if c['response_received']]
    tokens = [plan['requests_per_model'] * mean(c[name] for c in calls) / 1_000_000
              for name in ('prompt_tokens', 'completion_tokens')]
    costs = [sum(n * p for n, p in zip(tokens, rates)) for rates in (prices, other)]
    totals = [total + cost for total, cost in zip(totals, costs)]
    print(model, *(f'{cost:.2f} ₽' for cost in costs))
print('Всего', *(f'{total:.2f} ₽' for total in totals))
PY
```

## Что это значит для проекта

Это оценка на объём планового прогона. Фактический расход зависит от маршрута Caila, количества выходных токенов, кэша и ответов, после которых сессия останавливается. Caila умеет возвращать рублёвую стоимость вызова по флагу `mlp_include_cost`, поэтому при начале прогона можно сверить расчёт с фактическими списаниями. [Стоимость в ответе API](https://docs.caila.io/blog/2025/11/25/release/).
