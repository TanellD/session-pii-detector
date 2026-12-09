# Цифры в синтетическом email создавали вложенный телефон

- Дата: 9 декабря 2026 года.
- Автор: Андрей Копылов.
- Связано: [длинный диагностический срез](../experiments/2026-12-09-long-session-corpus.md).

## Что увидели

Regex v2 выделял в некоторых синтетических адресах email целиком и
телефон внутри него. Например, в `mail82052239461@example.invalid`
цифровая часть совпала с телефонным шаблоном. Нормализация остановила
обработку до линкера с `Unresolved cross-type overlap`. API вернул
`502 PIPELINE_FAILURE`.

## Доказательство

В `session-long-context-v1` — 12 таких остановок из 100 сессий.
Один пример — `long-61ef1d56c8a5/m8`. Версию v1 можно воспроизвести
на коммите `f11cb468d4890edb0f3741b4ac9a2168f7b1c931`, а прогнать
на текущей ветке с сохранением ошибок.

```powershell
# Сборка на коммите v1 в отдельном локальном checkout.
python -X utf8 tools/build_long_session_corpus.py --output data/experiments/session-long-context-v1
# Проверка готового входа актуальной версией тестового runner.
python -X utf8 tools/replay_service_corpus.py --adapter-revision v2 --record-failures --input data/experiments/session-long-context-v1/test/inputs/sessions.json --output data/experiments/long-context-smoke/v1-regex-repeat.json
```

## Что это значит для проекта

Сценарий с вложенным совпадением полезен для проверки нормализации.
Случайное правило выбора цифр в email влияло на покрытие теста длинной
истории. В v2 форматы контактов разведены, а исходный прогон v1 сохранён
для диагностики. После изменения тестовый API на regex v2 принял
все 100 сессий. Ошибки обработки в отчётах идут отдельным счётчиком.
[Команда повторного прогона](../experiments/2026-12-09-long-session-corpus.md#проверка-сервиса).
