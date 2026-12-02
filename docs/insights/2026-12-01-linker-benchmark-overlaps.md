# Покрытие линкера зависит от нормализации спанов

1 декабря 2026 года, Андрей Копылов.
Связано с задачей [#50](https://github.com/TanellD/session-pii-detector/issues/50)
и [локальным сравнением линкеров](../experiments/2026-12-01-cheap-linker.md).

При воспроизведении сохранённого NER нормализация завершилась с ошибкой
`Unresolved cross-type overlap` в 14 validation-сессиях и 13 test-сессиях.
Внутри каждого сплита список сессий совпадал у всех запущенных вариантов.
Пример — `synth-568413`, третья реплика. На gold-спанах этих отказов не было.

После запуска команд из отчёта сравнить ID ошибок можно из корня репозитория.

```powershell
python -X utf8 -c "import json; from pathlib import Path; p=Path('data/experiments/evaluation-followup-final'); print([(f.parent.name,[(r['session_id'],r['message_index'],r['error']) for r in json.loads(f.read_text(encoding='utf-8'))['failures']]) for f in sorted(p.glob('*/baseline-metrics.json'))])"
```

Этот случай входит в покрытие всей цепочки. При сравнении качества линкеров
нужно сохранить списки ошибок, показать долю завершённых у каждого метода
и пересчитать метрики на одинаковых session_id. Иначе изменение покрытия
можно принять за улучшение или ухудшение качества владельцев.
