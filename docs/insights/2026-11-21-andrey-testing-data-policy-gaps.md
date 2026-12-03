# Проверочный набор Андрея требует новой версии под согласованные изменения

- Дата: 2026-11-21.
- Автор: команда проекта.
- Связано: `data/experiments/data for testing/`, ветка `codex/33-40-41-session-evaluation-reviewed` на `60a9f6a`.

## Что увидели

Локальный пакет содержит корпус и исходники для пересборки, но не содержит `gold.json` и `author-alert-ledger.json`. Он предназначен для адаптера и линкера, а не является полным пакетом проверки первого алерта. Манифест привязан к `022bf62`, предшествующему договорённостям о checksum-фильтре и общем жёлтом `person`.

В `dev-03` размеченный ИНН не проходит checksum; в `test-06` её не проходят размеченные СНИЛС и карта. Это корректные примеры прежней политики извлечения, но после согласованного изменения они должны стать отрицательными примерами извлечения. Для сохранения положительного покрытия нужны отдельные синтетические примеры с правильными контрольными суммами. Исходный набор не изменялся.

## Доказательство

Локальная проверка без сети и запуска модели:

```powershell
@'
import json, pathlib, hashlib, collections
from benchmarks.pii_smoke.regex_detector import valid_inn, valid_snils, valid_luhn
root = pathlib.Path('data/experiments/data for testing/session-alerts-v1')
data = json.loads((root / 'sessions.json').read_text(encoding='utf-8'))
manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
for filename, key in [('sessions.json', 'sessions_sha256'), ('scenario-plan.json', 'scenario_plan_sha256'), ('authored-dialogues.json', 'authored_dialogues_sha256')]:
    print(filename, hashlib.sha256((root / filename).read_bytes()).hexdigest() == manifest[key])
print('classes', dict(collections.Counter(e['type'] for s in data for e in s['entities'])))
checks = {'individual_inn': valid_inn, 'snils': valid_snils, 'bank_card': valid_luhn}
for session in data:
    messages = {m['id']: m['text'] for m in session['messages']}
    for entity in session['entities']:
        if entity['type'] in checks:
            value = messages[entity['message_id']][entity['start']:entity['end']]
            print(session['session_id'], entity['id'], entity['type'], checks[entity['type']](value))
'@ | python -X utf8 -
git show origin/codex/33-40-41-session-evaluation-reviewed:tools/run_session_baselines.py
```

Хеши корпуса и исходников совпали с манифестом. Общего `person` и исключаемых `date_of_birth`, `relationship`, `special_category` в разметке нет. Baseline явно вызывает `predict(..., require_valid_checksum=False)` и записывает `checksum_required=False`; эти настройки расходятся с новым направлением. Его оценка использует `Calculator(policy_only=True)`, а не политику суммы риска HTTP-сервиса.

## Что это значит для проекта

- Выпустить новую версию данных, схемы/таксономии и ТЗ после согласования; менять исходники разметки и план сценариев, затем пересобирать производные файлы и хеши.
- Добавить независимые случаи общего `person`, выхода контекстного правила за спан, неправильного модельного телефона, пересечений и повторов. Синтетическая инъекция выхода GLiNER проверяет правило, но не вероятность ошибки модели.
- Не заменять правильные эталонные части ФИО позиционными ошибками адаптера. Различать качество извлечения и известное ограничение реализации.
- В `test-03` совместная принадлежность находится в `shared_owners`, а API сервиса допускает одного владельца или `null`; требуется явное правило преобразования без объявления общей информации собственностью одного человека.
- Не использовать старый эталон первого алерта для новой суммы риска. Для сквозной оценки нужен отдельный согласованный эталон и независимая проверка.

В ходе проверки данные, код и инструкция разметки не изменялись. Добавлена только эта заметка.
