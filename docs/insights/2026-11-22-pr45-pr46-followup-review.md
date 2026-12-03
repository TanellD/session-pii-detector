# PR адаптера и корпуса обновлены, но замечания закрыты частично

- Дата: 2026-11-22.
- Автор: команда проекта.
- Связано: PR #45 (`7fe3c84`), PR #46 (`e43a68a`).

## Что увидели

Оба PR открыты, GitHub pre-commit завершён успешно. Проверены новые коммиты и комментарии. Исходники каждой ветки распакованы из `git archive --format=zip` в отдельные игнорируемые каталоги `outputs/review-2026-11-22/olesia` и `andrey`, без переключения рабочей ветки.

У Олеси добавлен необязательный `russiannames`, реализация перенесена в `benchmarks/adapter/`. Общий телефонный фильтр отбрасывает `abc12`, но допускает несбалансированные скобки. При недоступном или неуспешном парсере старое правило по всему сообщению продолжает заменять исходное имя фамилией. Остаточный `FULL_NAME` сохраняется. Исключаемые категории остались в запросе модели и правилах. Прогон описан на прежнем `session-alerts-v1`, а не новом v2; полного сервисного прогона нет.

В новом разрешении однотипных пересечений найден отдельный дефект: `break` обрывает копирование уже накопленного результата. Последовательность кандидатов A, B, повтор A удаляет непересекающийся B.

У Андрея добавлены промпт расширения корпуса, схема `annotation-mvp-v2-review46`, списки владельцев, общий `person`, дополнительные проверки и отчёт v2. Но `review_steps()` заменяет список владельцев на `None`, поэтому совместный личный атрибут не участвует в профиле каждого владельца. Невалидные документы сохраняются как эталонные спаны, checksum применяется при алерте. Это расходится с запросом сохранять checksum как фильтр извлечения. Сама схема отличается от локального расширения `ownership-v2`; нужен явный импорт либо согласование схемы. В локальном переданном пакете всё ещё только v1, поэтому содержимое нового корпуса и его gold независимо не проверены.

## Доказательство

```powershell
git fetch origin --prune
gh pr view 45 --json state,headRefOid,comments,statusCheckRollup
gh pr view 46 --json state,headRefOid,comments,statusCheckRollup
```

В каталоге снимка Олеси команда `python -X utf8 -m unittest discover -s tests -p test_adapter.py` дала 5 успешных тестов. В каталоге снимка Андрея `python -X utf8 -m unittest discover -s tests -p test_session_alert_evaluation.py` дала 17 успешных тестов. Это проверки реализации, не метрики качества извлечения.

Дополнительная синтетическая проверка в каталоге снимка Олеси:

```powershell
$OutputEncoding = [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new()
@'
from unittest.mock import patch
from benchmarks.adapter import _rules_impl as rules
from benchmarks.adapter.adapter import extract
def model(text, fragment, kind='PERSON'):
    start = text.index(fragment)
    raw = [dict(label='x', start=start, end=start+len(fragment), score=.99)]
    return [(m.type, m.text, m.source) for m in extract(text, gliner_entities=raw, config={'labels': {'x': kind}})]
with patch.object(rules, 'NamesParser', None):
    print(model('Тестимир, фамилия Макетонов.', 'Тестимир'))
    text = 'Макетонов Тестимир Другомир Четвертович'
    print(model(text, text))
print(model('Телефон: abc12.', 'abc12', 'PHONE'))
print(model('Телефон: +7 (000 000-00-00.', '+7 (000 000-00-00', 'PHONE'))
def candidate(start, end):
    return dict(type='EMAIL', start=start, end=end, source='gliner', score=.9)
print(rules.resolve_conflicts('aa bb', [candidate(0, 2), candidate(3, 5), candidate(0, 2)]))
'@ | python -X utf8 -
```

Модель и парсер не устанавливались и не запускались. Проверка ошибки спана относится к явной fallback-ветке; частота её возникновения с рабочим парсером не измерена.

## Что это значит для проекта

Нельзя считать оба PR полностью закрывшими замечания. Перед интеграцией нужны исправление потери кандидатов, границ и fallback-типа, решение по исключаемым категориям, единая семантика совместных владельцев и checksum, передача нового корпуса. После этого нужны повторная оценка на v2 и отдельный сквозной прогон сервиса. Эталон алертов остаётся независимым от весов сервиса. Ветки не объединялись, внешние комментарии в рамках этой проверки не публиковались.
