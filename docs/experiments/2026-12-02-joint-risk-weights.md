# Раздельный подбор весов классов риска и порогов алерта

- Дата / автор: 2026-12-02, команда проекта. Подбор начат 2026-12-01.
- Issue: уточнение пользователя: требуются веса классов риска и пороги алерта отдельно для правил и Gemma.
- Гипотеза: изменение весов дополнительно к порогам улучшит качество алертов по сравнению с подбором только порогов.

## Настройка

Предыдущий [эксперимент](2026-12-01-separate-thresholds-heldout.md) менял только
пороги алерта: веса классов оставались одинаковыми у методов. Здесь подбираются
веса классов и два порога отдельно для каждого линкера. Confidence NER не меняется.

- Данные: синтетический `session-benchmark-2400-v5`, опубликованный HF v0.1.
- Калибровка: одинаковые успешные validation-сессии обоих методов из `data/experiments/gemma-rules-accumulation-baseline-final-2026-12-01`.
- Test: сохранённые полные назначения из `data/experiments/linker-calibrated-heldout-final-2026-12-01`. Не требуется новый инференс NER или Gemma.
- Runtime: `e5484703e18fcdc9e9cf2f8336ed1855587b946b`; код эксперимента — рабочие изменения поверх `07f0aea` корневого дерева.
- Линкеры: `context_rules` из PR54@62c9ddb и Gemma-4-31B-IT с прежним конфигом и промптом; детекция regex + GLiNER v2 одинакова.
- Среда: Windows, CPU, Python из `outputs/session-adapter-integration/.venv-gliner`.
- Политика алерта не подаётся линкеру и не меняет сохранение фактов: изменение весов допускает повторный расчёт по сохранённым назначениям.
- Успешные сессии и отказы не пересматриваются. Все ошибки остаются вне условных метрик, с отчётом покрытия.

Оба метода используют одинаковый протокол поиска: сетку положительных весов,
перебор обоих порогов при исходных весах, случайные совместные начальные точки
с фиксированным seed, затем покоординатное уточнение лучших точек. Меняются
оба порога, без фиксации порога человека при подборе весов. Это эвристический
поиск, гарантий глобального оптимума нет.

Точная сетка и параметры записаны в `selection.json` и в исходнике команды ниже.
Критерий: максимум F2-timely, затем F2-session, затем минимальное L1-отклонение
весов и порогов от исходной политики. Это также выбирает представителя среди
эквивалентных масштабов; веса не являются вероятностями идентификации.

Красные и комбинационные правила сохранены. Веса красных классов фиксированы;
веса отсутствующих классов сохраняются исходными. Веса некрасных классов не могут
превышать ни один из двух порогов: одиночный некрасный факт не вызывает score_rule.
Рабочая конфигурация сервиса автоматически не заменяется результатами эксперимента.

## Команды и воспроизведение чисел

Подбор читает только validation; аргумент с test для режима `fit` запрещён:

```powershell
& ./outputs/session-adapter-integration/.venv-gliner/Scripts/python.exe -u -X utf8 tools/calibrate_common_linker_weights.py fit --runtime outputs/session-adapter-integration --comparison data/experiments/gemma-rules-accumulation-baseline-final-2026-12-01 --output data/experiments/linker-joint-weights-calibration-final-2026-12-01
```

После записи selection выполнен отдельный пересчёт test. Проверены отсутствие
пересечения ID, версии кода линкера/нормализации/pipeline, конфиг и промпт.
Для каждого метода fast replay совпал со штатным RiskEvaluator на всех успешных
validation и test-сессиях. Замороженная selection копируется в результат:

```powershell
& ./outputs/session-adapter-integration/.venv-gliner/Scripts/python.exe -u -X utf8 tools/calibrate_common_linker_weights.py evaluate --runtime outputs/session-adapter-integration --selection data/experiments/linker-joint-weights-calibration-final-2026-12-01 --test-run data/experiments/linker-calibrated-heldout-final-2026-12-01 --output data/experiments/linker-joint-weights-test-verified-2026-12-02
```

Для повторного запуска этих команд нужен новый output. Прочитать все приведённые
ниже веса, метрики, покрытие и поддержку классов без runtime и без API:

```powershell
@'
import json, hashlib
from pathlib import Path
cal = Path('data/experiments/linker-joint-weights-calibration-final-2026-12-01/selection.json')
out = Path('data/experiments/linker-joint-weights-test-verified-2026-12-02')
s = json.loads(cal.read_text(encoding='utf-8'))
r = json.loads((out/'report.json').read_text(encoding='utf-8'))
assert hashlib.sha256(cal.read_bytes()).hexdigest() == r['selection_sha256']
assert s == json.loads((out/'frozen-selection.json').read_text(encoding='utf-8'))
print({k:v for k,v in r.items() if k!='methods'})
for method, row in r['methods'].items():
    print(method, row['policy'])
    print('support:', s['methods'][method]['support'])
    print('coverage:', row['completed'], row['failed'], row['unattempted'])
    for key in ('validation','test_common','test_all_completed'):
        print(key, {k:v for k,v in row[key].items() if k!='offsets'})
'@ | python -X utf8 -
```

## Веса и пороги

Подбор на общей validation-части: 448 сессий. Веса классов:

| Класс | Правила | Gemma |
|---|---:|---:|
| address | 0,80 | 0,65 |
| email | 0,70 | 0,75 |
| person | 0,50 | 0,25 |
| last_name | 0,55 | 0,60 |
| occupation | 0,80 | 0,35 |
| organization | 0,45 | 0,30 |
| geography | 0,25 | 0,15 |
| sex | 0,10 | 0,20 |
| phone | 0,30 | 0,30 |
| age | 0,10 | 0,10 |
| first_name | 0,10 | 0,10 |
| patronymic | 0,10 | 0,10 |
| fi, io, fo, fio | 0,30 | 0,30 |
| passport, snils, individual_inn, bank_card | 1,00 | 1,00 |

У обоих методов `fi`, `io`, `first_name` не представлены в признаках калибровки;
у правил также нет `fo`. Эти значения сохранены, а не оценены по данным.
Остальные неизменившиеся некрасные веса участвовали в поиске, но остались исходными.
Красные классы имеют фиксированный вес и обязательное правило алерта.

| Порог алерта | Правила | Gemma |
|---|---:|---:|
| Человек | 0,80 | 0,85 |
| Неизвестные владельцы | 1,20 | 1,20 |

Численный алерт возникает при **score > threshold**, равенства недостаточно.
Обязательные красные/комбинационные правила могут дать алерт независимо от суммы.
Для человека повторы типа не увеличивают сумму, части имени преобразуются
в составные признаки; для неизвестных используется дедупликация по типу и значению,
а не предположение, что все факты принадлежат одному человеку.

## Результаты

Исходный test — 480 сессий; общая успешная часть — 443 сессии. Все числа ниже
воспроизводятся командами выше и считаются по `docs/kb/metrics.md`.

| Метрика | Правила | Gemma |
|---|---:|---:|
| F2-timely validation, результат подбора | 86,73% | 92,69% |
| F2-timely общего test, новые веса и пороги | 90,49% | 92,09% |
| F2-timely общего test, прежний подбор только порогов | 83,97% | 84,89% |
| F2-session общего test | 93,01% | 94,86% |
| TP / FP / FN timely | 158 / 43 / 10 | 170 / 29 / 11 |
| TP / FP / FN session | 173 / 29 / 9 | 177 / 28 / 5 |
| FP0, уверенно отрицательные | 0/118 = 0% | 0/118 = 0% |
| Алерты на всех отрицательных | 29/261 = 11,11% | 28/261 = 10,73% |
| Успешных / исходный test | 467/480 | 443/480 |
| Ошибок / неоценённых входов | 13 / 0 | 37 / 0 |
| F2-timely всех своих успешных | 89,66% | 92,09% |

Прежний подбор только порогов воспроизводится командой из предыдущего отчёта:

```powershell
python -X utf8 tools/report_calibrated_linkers_test.py --calibration data/experiments/linker-common-calibration-2026-12-01 --test-run data/experiments/linker-calibrated-heldout-final-2026-12-01
```

Последняя строка новой таблицы относится к разным успешным подмножествам;
для прямого сравнения нужна строка общего test. Отказы не превратились в TN.
Назначения владельцев не менялись, поэтому качество pairwise осталось прежним
и не улучшилось от изменения весов риска.

## Анализ ошибок и ограничения

Более высокие пороги и новые веса уменьшили ложные алерты, но увеличили число
пропущенных положительных сессий по сравнению с подбором только порогов.
Фиксированные комбинационные и красные правила ограничивают то, что вообще
может исправить подбор весов.

При проверке сопоставимости найдено различие способов хеширования промпта:
`run_cached_validation.py` использует SHA256 JSON-строки, новый runner — SHA256
самого UTF-8 текста. Проверка пересчитывает оба хеша из одного PROMPT и сверяет
код линкера; содержимое совпадает. Это не изменение промпта между выборками.

Test уже просматривался в предыдущих экспериментах, в том числе в прошлом
ответе пользователю. В этом поиске его не использовали для выбора параметров,
но повторную оценку нельзя представлять как результат на совершенно новом
непросмотренном корпусе. Для окончательного подтверждения нужен новый закрытый
набор, особенно при дальнейших итерациях настройки.

Синтетические шаблоны и малое число независимых семейств ограничивают переносимость.
Многие веса слабо определены: например, occupation представлен только в десяти
validation-сессиях у каждого метода. Результат — конфигурация для данного
benchmark, а не установленная мера чувствительности класса и не вероятность.
Версия весов удалённой Gemma неизменяемой ревизией API не закреплена.

## Вывод

### Дополнительная диагностика состава test

По уточняющему вопросу о влиянии простых сценариев после основного результата
проверен срез без `document` и `address`. Параметры не менялись. Это выбранная
после оценки диагностика, а не новый независимый benchmark линковки.

Команда воспроизводит размеры и метрики обоих срезов из новых предсказаний:

```powershell
@'
import json, sys
from pathlib import Path
runtime = Path('outputs/session-adapter-integration').resolve()
sys.path[:0] = [str(runtime/'src'), str(runtime/'tools'), str(runtime)]
from calibrate_cached_risk import measured
source = Path('data/experiments/linker-calibrated-heldout-final-2026-12-01')
run = Path('data/experiments/linker-joint-weights-test-verified-2026-12-02')
gold = {r['session_id']:r for r in json.loads((source/'input-snapshot.json').read_text(encoding='utf-8'))['records']}
pred = {m:json.loads((run/(m+'-predictions.json')).read_text(encoding='utf-8')) for m in ('cached_gemma','context_rules')}
common = set.intersection(*({p['session_id'] for p in rows} for rows in pred.values()))
positive = [gold[sid] for sid in common if gold[sid]['expected_first_alert'] is not None]
print('positive', len(positive), 'document', sum(r['mode']=='document' for r in positive),
      'document+address', sum(r['mode'] in ('document','address') for r in positive))
for method, rows in pred.items():
    for label, excluded in [('full',set()), ('without_document_address',{'document','address'}), ('simple',None)]:
        selected = [r for r in rows if r['session_id'] in common and
                    (gold[r['session_id']]['mode'] in ('document','address') if excluded is None
                     else gold[r['session_id']]['mode'] not in excluded)]
        value = measured(selected, [r['first_alert'] for r in selected])
        print(method, label, len(selected), value['timely'], value['session'])
'@ | ./outputs/session-adapter-integration/.venv-gliner/Scripts/python.exe -X utf8 -
```

В общем успешном test положительных сессий 182. Из них `document` — 95
(52,20%), вместе с `address` — 116 (63,74%). На этих двух группах оба метода
дали 116 точных алертов, без FP/FN. Документные красные атрибуты вызывают
обязательный алерт независимо от владельца; адресные случаи также могут
требовать комбинационного правила. Само равенство метрик на группе не доказывает,
что принадлежность не нужна для любого случая этого типа.

| Срез | Сессий | F2-timely правил | F2-timely Gemma | Разница Gemma − правила |
|---|---:|---:|---:|---:|
| Общий test | 443 | 90,49% | 92,09% | 1,60 п.п. |
| Без document/address | 327 | 71,67% | 78,72% | 7,04 п.п. |

Число отрицательных сессий при исключении этих положительных сценариев не
меняется; изменение баланса тоже влияет на величину F2. Срез подтверждает
сглаживание общей разницы за счёт одинаково решаемой части, но не измеряет
изолированный причинный эффект линкера: NER, правила риска и распределение
сценариев продолжают влиять на результат.

### Общий итог

При совместном подборе весов и порогов оба метода улучшили наблюдаемое качество
алертов относительно настройки только порогов. На общей test-части Gemma выше
по F2-timely на 1,60 п.п.; статистическая значимость не установлена. Близость
итогового качества не означает сходство группировки атрибутов линкерами.

Данные и ответы API остаются вне Git. Повторный инференс не выполнялся;
исходный код и документация подготовлены вместе в рабочем дереве.

Проверены неизменность замороженной selection, совпадение политик fit/evaluate,
ограничения на все веса, фиксированные красные классы и отсутствие неоценённых
входов. Проверки агрегации прошли:

```powershell
python -X utf8 -m unittest discover -s tests -p test_accumulation_benchmark.py
```
