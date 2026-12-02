# Локальные правила вместо Gemma на session-benchmark-2400-v5

Продолжение: [сопоставление с Gemma на одинаковых NER-кандидатах, отдельная
калибровка весов и порогов, общий test и итоговый вывод](2026-12-02-common-linker-summary.md).
Исходные результаты ниже сохранены как отдельный этап эксперимента.

1 декабря 2026 года, Андрей Копылов.
Задача [#50](https://github.com/TanellD/session-pii-detector/issues/50).

Проверяем, достаточно ли правил с короткой историей для определения
владельцев и первого алерта без вызовов модели.

## Настройка

- Код `e66a01459384bfec88729ef99422674561b6e9b5`. Пакет
  `cheap-linker-benchmark-v1-2026-11-26`, SHA-256 манифеста
  `f7d0ad2d07d9d3e68477c31877c389e549b63982f8e3fdc2057a8729ec9179f6`.
  [Версия данных и контракт](../data/cheap-linker-benchmark.md).
- `context_rules` использует имена, явные ссылки на говорящего, признаки
  общей принадлежности и служебности. `context_rules_backoff` дополнительно
  пробует самый ранний однозначный профиль для ссылки на говорящего.
  Правила составлены по train. В обоих режимах состояние берётся из
  собственных предыдущих назначений и последних трёх сообщений.
  В режиме gold линкер получает эталонные границы и типы спанов.
- Оба кандидата используют стандартную библиотеку Python и [лицензию
  репозитория](../../README.md#лицензия). Обучения, весов, GPU и
  платных запросов нет. Для дальнейшей правки правил нужна размеченная
  выборка с принадлежностью, особенно при нескольких людях.
- Замер на CPU Ryzen 5 5600G, Python 3.13.0. Время вызова линкера
  фиксировалось в успешных сессиях последовательно, без загрузки модели
  или нового инференса NER. Базовые пороги `0.50 / 0.50` из пакета.

## Воспроизведение

Из корня репозитория с распакованным пакетом и его
[зависимостями](../data/cheap-linker-benchmark.md#запуск-и-live-отчёт).
При повторе укажите новый каталог в `$Runs`.

```powershell
$Package = 'data/experiments/cheap-linker-benchmark-v1-2026-11-26'
$Runs = 'data/experiments/evaluation-followup-final'
foreach ($Method in 'all_unknown','one_person','context_rules','context_rules_backoff') {
    foreach ($Mode in 'gold','real-ner') {
        python -X utf8 tools/run_linker_benchmark.py --package $Package --split validation --mode $Mode --linker "cheap_linker_baselines:${Method}" --run "$Runs/$Method-validation-$Mode"
    }
}
foreach ($Method in 'context_rules','context_rules_backoff') {
    python -X utf8 tools/calibrate_cached_risk.py --run "$Runs/$Method-validation-real-ner" --thresholds-only --allow-incomplete
}
foreach ($Method in 'all_unknown','one_person','context_rules') {
    python -X utf8 tools/run_linker_benchmark.py --package $Package --split test --mode real-ner --linker "cheap_linker_baselines:${Method}" --run "$Runs/$Method-test-real-ner"
}
python -X utf8 tools/run_linker_benchmark.py --package $Package --split test --mode gold --linker cheap_linker_baselines:context_rules --run "$Runs/context_rules-test-gold"
$Policy = "$Runs/context_rules-validation-real-ner/calibration/recommended-policy.json"
python -X utf8 tools/run_linker_benchmark.py --package $Package --split test --mode real-ner --linker cheap_linker_baselines:context_rules --policy $Policy --run "$Runs/context_rules-test-real-ner-calibrated"
python -X utf8 tools/watch_cached_validation.py --run "$Runs/context_rules-test-real-ner-calibrated" --once
```

`baseline-metrics.json` содержит счётчики, precision/recall, offset, FP0 и
время. `predictions/` и `failures/` содержат посессионные исходы.
`identity.json` сохраняет хеши пакета, политики и кода.
`calibration/report.json` содержит выбор порогов и разбивку по группам.

## Validation

На gold завершились 480/480 сессий, на сохранённом NER — 466/480
с совпадающим набором ошибок у всех методов.

| Метод | Pairwise F1, gold | F2-timely, gold | F2-timely, реальный NER, общие пороги | F2-timely, реальный NER, подбор |
|---|---:|---:|---:|---:|
| `all_unknown` | 0% | 80,00% | 77,74% | — |
| `one_person` | 61,97% | 86,86% | 72,86% | — |
| `context_rules` | 16,03% | 65,31% | 69,32% | 80,87% |
| `context_rules_backoff` | 28,27% | 56,05% | 57,99% | 80,24% |

До оценки test выбрали `context_rules` по F2-timely на validation с
сохранённым NER. Оба порога зафиксировали на `0.35`. Веса остались прежними.

## Test

На реальном NER во всех строках завершились одни и те же 467/480 сессий.
Pairwise рассчитан по точным совпадениям границ и типа (678 из 1448
эталонных упоминаний в завершённых сессиях). FP0 учитывает уверенно
отрицательные. TP/FP/FN в таблице относятся к F2-timely.

| Метод и пороги | Pairwise F1 | TP / FP / FN | Precision / recall, timely | F2-timely | F2-session | FP0 |
|---|---:|---:|---:|---:|---:|---:|
| `all_unknown`, общие | 0% | 155 / 117 / 19 | 56,99% / 89,08% | 80,06% | 85,91% | 0/118 |
| `one_person`, общие | 92,11% | 138 / 80 / 42 | 63,30% / 76,67% | 73,56% | 75,46% | 0/118 |
| `context_rules`, общие | 0% | 115 / 4 / 72 | 96,64% / 61,50% | 66,32% | 67,35% | 0/118 |
| `context_rules`, после подбора | 0% | 162 / 122 / 10 | 57,04% / 94,19% | 83,33% | 87,64% | 12/118 |

У `context_rules` медианный абсолютный offset равен 0 при обоих наборах
порогов. Из обнаруженных положительных сессий было 2 ранних и 1 поздняя
при общих порогах, 17 ранних и 4 поздних после подбора. Изменение порогов
сохранило те же назначения владельцев. Медиана свежего вызова при общих
порогах — около 0,05 мс, p95 — около 0,11 мс.

На gold `context_rules` обработал 480/480 сессий. Pairwise F1 составил
35,80% (232 TP, 8 FP и 824 FN), F2-timely и F2-session — по 61,30%.
Этот результат включает ошибки линкера при точных границах спанов.

## Разбор

- Разделение одного человека. На реальном NER правила не восстановили
  ни одной из 245 эталонных пар на совпавших спанах. Среди точных
  совпадений с известным владельцем отсутствовали `first_name` и
  `person`, на которые опираются повторные ссылки в правилах.
  Нулевая метрика пар не означает, что все отдельные спаны без владельца.
- Смешение людей. Высокое значение pairwise у `one_person` на реальном
  NER обусловлено составом совпавших спанов. Метод склеил 42 пары разных
  людей, а на gold validation — 1296. Его результат показывает ограничение
  оценки только на совпавших спанах.
- Общий и неизвестный владелец. `synth-798961/m2` потерял общую
  принадлежность телефона. В `synth-933149/m2` почта с неизвестным
  владельцем осталась без владельца. Служебность сохранилась у телефона
  в `synth-132868/m2`, но потерялась у почты в `synth-774201/m5`.
  Эти случаи можно сверить в `input-snapshot.json` и `predictions/`.
- Пересечения типов. Все отказы на сохранённом NER произошли до линкера.
  [Сверка покрытия](../insights/2026-12-01-linker-benchmark-overlaps.md).

Правила годятся как быстрый ориентир для экспериментов. Нулевая
полнота пар владельцев при реальном NER и рост ложных алертов после
подбора порогов мешают рекомендовать их для замены Gemma.
В [сводке Gemma](2026-11-26-gemma-metrics-summary.md) — другое
подмножество успешных validation-сессий. Для прямого сравнения
нужны посессионные результаты Gemma на том же входе и окне контекста.
Тогда можно пересчитать метрики на общем наборе session_id при общих
и отдельно подобранных порогах и сопоставить время и стоимость.
