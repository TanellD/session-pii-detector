# Строгий контракт GigaChat устойчив, но качество уступает сохранённой Gemma

- Дата: 2026-12-03.
- Автор: команда проекта.
- Связано: [полный эксперимент](../experiments/2026-12-03-gigachat-array-v3-full.md).

## Что увидели

array-v3 завершил весь validation/test без ошибок линкера. Ошибки
принадлежности и алертов остались: валидный JSON не гарантирует правильной связи.

## Доказательство

На 2639 ответах — ноль ошибок схемы. Успешны 466/480 validation и 467/480
test; остальные остановлены нормализацией. Общий test с сохранённой Gemma:
443 сессии, одинаковые NER spans, пакет, gold, prompt и окно контекста.
Pairwise F1 GigaChat 91.10%, Gemma 99.10%; F2-timely при отдельных политиках
83.89% и 92.09%. У GigaChat 34 ложные пары против нуля у Gemma.

Пересчёт без API:

```powershell
& ../session-adapter-integration/.venv-gliner/Scripts/python.exe -X utf8 tools/report_gigachat_full.py --run data/experiments/gigachat-array-v3-full-20261203 --gemma-run ../../data/experiments/linker-calibrated-heldout-final-2026-12-01 --gemma-selection ../../data/experiments/linker-joint-weights-calibration-final-2026-12-01/selection.json --gemma-test-report ../../data/experiments/linker-joint-weights-test-verified-2026-12-02
```

## Что это значит для проекта

Формат исправлен, но следующий резерв качества — уменьшение лишних связей
и ложных алертов. Нельзя ранжировать модели только по доле успешных ответов.
Калибровочные срезы различаются из-за покрытия, test уже исследовался ранее;
это сравнение существующих конфигураций, не новая независимая финальная оценка.
