# Выбор линкера после MVP

12 декабря 2026 года · @vladimirtimoshenko · [задача #56](https://github.com/TanellD/session-pii-detector/issues/56)

**Рекомендация — сохранить Gemma-4-31B-IT с политикой MVP.** В опубликованном
парном сравнении Gemma точнее GigaChat группирует атрибуты и даёт меньше
ложных алертов. Новый локальный кандидат `context-nb-v1` обходится без GPU,
но плохо переносит смену формулировок и длины диалога. Особенно заметны
пропуски алертов при нескольких людях. Численный допуск на потерю качества
остаётся вопросом для команды.

## Что проверили заново

Гипотеза — по контексту атрибута можно предсказать его владельца на CPU
и улучшить своевременность алертов относительно `context_rules`.
Код и контрольные суммы весов и политик зафиксированы до проверки
в [коммите f8cc7a0](https://github.com/TanellD/session-pii-detector/commit/f8cc7a0d3a101c9383db52f6634a27cc83276c5c)
на базе `da11260`. Исходный код доступен по [MIT](../../LICENSE-MIT)
или [Apache-2.0](../../LICENSE-APACHE). Обучающие данные команды
[tanellD/session-pii-dataset](https://huggingface.co/datasets/tanellD/session-pii-dataset/tree/v0.1)
выпущены по CC BY 4.0. В Git хранится код восстановления весов.

- Мультиномиальный наивный Байес со сглаживанием Лапласа обучен на
  `train/targets/linker-supervised.jsonl` пакета `cheap-linker-benchmark-v1-2026-11-26`.
  Модель использует тип, до шести русских слов слева и трёх справа.
  Значения кандидатов маскируются. Классы обозначают позицию человека
  в порядке появления, общую принадлежность, неизвестный или служебный контакт.
  Порядок знакомства с людьми может меняться, и модель ошибается при смене темы.
- Веса — JSON со счётчиками, 6212 байт, SHA-256
  `490b24a94a9bb6d3779c95da96a1b5b2251482c4bf315e524afd5ec22c740787`.
  Контракт [локального линкера](../data/cheap-linker-benchmark.md) требует один
  элемент `assignments` на кандидата с `candidate_id`, `owners`, `service_contact`.
  Каждый метод строит собственную историю последовательно, на входе только
  текущие кандидаты, предыдущие профили и окно до трёх предыдущих реплик.
  В режиме gold из эталона используются типы и границы. Владельцы, будущие
  реплики и первый алерт предсказателю недоступны.
- Веса риска и оба порога подбирались для каждой пары метод × режим отдельно
  на validation. У обоих методов 480/480 успешных с gold и 466/480 с сохранённым
  regex + GLiNER v2. Остальные 14 прерваны нормализацией. Подбор для NER
  условен по успешным сессиям. На длинные и новые диалоги перенесены политики
  gold без дополнительного подбора. Команды ниже фиксируют seed и число проб.
- Старый test v5 уже изучался. [Длинный корпус](2026-12-09-long-session-corpus.md)
  тоже диагностический. После фиксации модели собраны шесть новых пар
  двухрепликовых диалогов с разными адресатами контактов. В каждой паре
  один положительный и один отрицательный исход. Авторские метки проверены
  калькулятором `policy_only`. Все выборки разделены по ID. Свежий срез мал,
  у каждой пары общая завязка. Независимая проверка людьми по
  [#25](https://github.com/TanellD/session-pii-detector/issues/25) и
  [#40](https://github.com/TanellD/session-pii-detector/issues/40) остаётся открытой
  частью методики. Для ранжирования всех моделей потребуется ещё одна выборка.

## Результаты локального прогона

Все строки воспроизводятся командами из раздела «Воспроизведение».
Для каждого среза у обоих методов совпали успешные сессии и нормализованные
кандидаты. Считаем [метрики проекта](../kb/metrics.md) на итоговых парах
точно совпавших упоминаний. Неизвестные эталонные владельцы исключены.
Прочерк означает пустой знаменатель.

| Выборка | Метод | Успех | P / R / F1 пар, % | F2-timely, % | F2-session, % | Ложные / все отрицательные | FP0 |
|---|---|---:|---:|---:|---:|---:|---:|
| v5, gold | Правила | 480/480 | 96,67 / 21,97 / 35,80 | 81,11 | 84,86 | 37/285 | 0/120 |
| v5, gold | NB | 480/480 | 61,54 / 62,88 / 62,20 | 84,42 | 86,12 | 13/285 | 0/120 |
| v5, NER | Правила | 467/480 | — / 0 / 0 | 91,71 | 94,66 | 49/278 | 0/118 |
| v5, NER | NB | 467/480 | 91,16 / 54,69 / 68,37 | 78,69 | 82,72 | 36/278 | 0/118 |
| Длинные, gold | Правила | 100/100 | — / 0 / 0 | 68,18 | 76,92 | 20/50 | 20/40 |
| Длинные, gold | NB | 100/100 | 42,86 / 27,27 / 33,33 | 0 | 22,73 | 10/50 | 10/40 |
| Новые пары, gold | Правила | 12/12 | 100 / 16,67 / 28,57 | 86,21 | 90,91 | 3/6 | 3/6 |
| Новые пары, gold | NB | 12/12 | 40 / 33,33 / 36,36 | 51,72 | 51,72 | 2/6 | 2/6 |

На v5 с NER каждый метод остановился в 13 сессиях на пересечениях типов
при нормализации. Ошибок контракта нет. HTTP для локальных методов
не используется. Отказы исключены из качества, сохранены в покрытии.
С NER совпало 678 из 1448 упоминаний, из них 94 без владельца.
В gold оценены 1400 из 1506. Состав пар различается между режимами.
На NER правила пропустили все 245 положительных пар, при этом дали
166 точных алертов. Вердикт зависит также от обязательных правил
и накопления неизвестных фактов.

| Срез v5 с NER | Успех | F1 пар, правила / NB, % | F2-timely, правила / NB, % |
|---|---:|---:|---:|
| Один человек | 118 | 0 / 61,95 | 93,28 / 72,99 |
| Два | 114 | 0 / 71,83 | 92,71 / 79,37 |
| Три | 117 | 0 / 70,07 | 89,29 / 82,82 |
| Короткие | 233 | 0 / 70,81 | 92,22 / 80,18 |
| Длинные внутри v5 | 234 | 0 / 65,57 | 91,21 / 77,25 |
| Телефон | 157 | 0 / 29,63 | 77,14 / 50,80 |
| Email | 91 | 0 / 18,75 | 59,14 / 27,13 |
| Фамилия | 149 | 0 / 51,35 | 84,03 / 61,43 |

Сложность задана числом людей и длиной по [политике генерации](../data/synthetic-session-generation-policy.md).
В группе без людей на v5 с NER обе F2-timely и обе F1 пар не определены.
Для классов считаем пары, затрагивающие тип, и алерты сессий с таким
эталонным типом. Срезы пересекаются. Счётчики упоминаний характеризуют
весь срез сессий. Полные счётчики, распределение offset и разбивка ошибок
содержатся в JSON по измерениям.

### Ошибки и смещение первого алерта

Разбор назначения владельцев выполнен на validation. Для проверки примеров
сопоставьте по ID `input-snapshot.json` и `predictions/<ID>.json` в каталоге
прогона `nb-<режим>-validation`.

- `synth-823661`, gold. Модель присоединила имя второго человека к первому,
  затем оставила телефон без владельца. Три ложных и три пропущенных связи.
- `synth-826472`, NER. Два упоминания одного телефона в репликах 7 и 8
  оказались у разных владельцев, потеряна одна пара.
- `synth-909137`, NER. Модель объединила людей, хотя алерт сработал точно
  на реплике 4. В зачёт попала одна ложная пара.

На test v5 с NER правила дали 22 ранних, 166 точных и 0 поздних алертов,
NB — 7, 144 и 6. У обоих p95 абсолютного offset равен одной реплике.
На 100 длинных диалогах у NB из 50 положительных сессий 40 пропусков,
10 ранних алертов, p95 абсолютного offset среди сработавших равен 59 репликам.
На новых парах NB пропустил 3 из 6 положительных сессий.
Поэтому рост F1 пар сам по себе недостаточен для замены.

## Контроль по опубликованным экспериментам

На 443 общих успешных сессиях старого test с одинаковым NER у Gemma
pairwise P/R/F1 составили 100 / 98,21 / 99,10%, у GigaChat array-v3 —
86,35 / 96,41 / 91,10%. F2-timely составила 92,09% и 83,89%, F2-session —
94,86% и 89,36%, ложных алертов 28 и 67 из 261. Обработано 443 и 467 из 480.
У Gemma 12 остановок нормализации, 19 нарушений контракта, 5 тайм-аутов
и один HTTP 504. У GigaChat 13 остановок нормализации.
Команды пересчёта и исходные счётчики приведены в
[отчёте GigaChat](2026-12-03-gigachat-array-v3-full.md) и
[разборе отказов](2026-12-01-separate-thresholds-heldout.md).
P и R получаются из TP/FP/FN командой
`python -c "for t,p,n in [(219,0,4),(215,34,8)]: print(t/(t+p),t/(t+n))"`.
Сырые назначения этих двух запусков отсутствуют в локальном пакете.
Поэтому прямую разницу NB с Gemma на общих ID здесь не оцениваем.

## Скорость и ресурсы

macOS, Apple M4, Python 3.12.13, один процесс на метод, один worker,
один проход v5 test с NER. Каждый метод выполнил 1425 вызовов без кэша.
Время охватывает функцию линкера, включая вызовы до отказа, квантили nearest-rank.
RSS включает Python, чтение корпуса и оценщик. Разницу RSS в одном прогоне
нельзя приписать весам модели.

| Метод | p50 / p95 / p99, мкс | Пик RSS, МиБ | Плата за API и GPU |
|---|---:|---:|---:|
| Правила | 9,63 / 23,71 / 34,71 | 89,73 | 0 |
| NB | 8,33 / 23,75 / 44,75 | 88,80 | 0 |

Электроэнергия и амортизация исключены. Повторные замеры времени и памяти
будут различаться. В [прежнем прогоне GigaChat](2026-12-03-gigachat-array-v3-full.md)
на A40 48 GB при четырёх сессиях HTTP p50/p95 составили 1,102/1,812 с.
Стоимость активного времени GPU на test около $0,070 по формуле
`python -c "print(428.354 * 0.59 / 3600)"`, без запуска сервера и диска.
Фактическое списание и пик VRAM неизвестны. Для сравнения двух LLM по
скорости и цене потребуется согласованный парный прогон на общей GPU.
В этом эксперименте расходы на GPU и API равны нулю.

## Воспроизведение

Из корня репозитория в Bash на macOS. Нужен распакованный
[пакет с сохранённым NER](../data/cheap-linker-benchmark.md),
SHA-256 манифеста `f7d0ad2d07d9d3e68477c31877c389e549b63982f8e3fdc2057a8729ec9179f6`.
Архив содержит выходы детектора, которые требуются дополнительно к публичному
корпусу. Используйте новый каталог результатов для каждого повтора.
На Linux замените `/usr/bin/time -l` на `/usr/bin/time -v` и учитывайте единицы RSS.

```bash
set -e
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-service-test.txt numpy==2.5.5
base=data/experiments/cheap-linker-benchmark-v1-2026-11-26
out=data/experiments/selection-56
py=.venv/bin/python
$py tools/build_long_session_corpus.py --output data/experiments/session-long-context-v2
$py tools/context_nb_linker.py --package "$base" --output "$out/weights.json"
for method in rules nb; do
  for mode in gold real-ner; do
    run="$out/$method-$mode-validation"
    if [ "$method" = rules ]; then
      set -- --linker cheap_linker_baselines:context_rules
    else
      set -- --linker context_nb_linker:load --linker-weights "$out/weights.json"
    fi
    $py tools/run_linker_benchmark.py --package "$base" --split validation --mode "$mode" "$@" --no-local-cache --run "$run" > "$run.log" 2>&1
    $py tools/calibrate_cached_risk.py --run "$run" --allow-incomplete --trials 1500 --seed 20261201
  done
done
for mode in gold real-ner; do
  $py tools/report_linker_selection.py --run "rules=$out/rules-$mode-validation" --run "nb=$out/nb-$mode-validation" --output "$out/$mode-validation.json"
done
$py tools/build_linker_holdout.py --output "$out/contacts"
for sample in real-ner gold long contacts; do
  package="$base"
  mode=gold
  case "$sample" in
    real-ner) mode=real-ner ;;
    long) package=data/experiments/session-long-context-v2 ;;
    contacts) package="$out/contacts" ;;
  esac
  for method in rules nb; do
    run="$out/$method-$sample-test"
    policy="$out/$method-$mode-validation/calibration/recommended-policy.json"
    if [ "$method" = rules ]; then
      set -- --linker cheap_linker_baselines:context_rules
    else
      set -- --linker context_nb_linker:load --linker-weights "$out/weights.json"
    fi
    /usr/bin/time -l $py tools/run_linker_benchmark.py --package "$package" --split test --mode "$mode" "$@" --no-local-cache --policy "$policy" --run "$run" > "$run.log" 2>&1
  done
  $py tools/report_linker_selection.py --run "rules=$out/rules-$sample-test" --run "nb=$out/nb-$sample-test" --output "$out/$sample-test.json"
done
```

В `*-test.json` смотрите `common.methods` и `common.slices`, в `runs` —
все исходы, идентификаторы, примеры и тайминги в секундах.
В `*-validation.json` алерты посчитаны с исходной политикой.
Результаты калибровки лежат в `calibration/report.json`.
Политику каждого метода и режима сохраняет `calibration/recommended-policy.json`.
Для сверки весов, политик, времени и RSS на macOS выполните

```bash
shasum -a 256 "$out/weights.json" "$out"/*-validation/calibration/recommended-policy.json
git show -s --format=%B f8cc7a0
grep 'maximum resident set size' "$out"/*-real-ner-test.log
$py - "$out" <<'PY'
import json, sys
from pathlib import Path
for path in sorted(Path(sys.argv[1]).glob('*-test.json')):
    report = json.loads(path.read_bytes())
    for method, result in report['runs'].items():
        print(path.name, method, result['coverage'], result['timing'])
    for dimension in ('people_count', 'length_group', 'gold_class'):
        for label, group in report['common']['slices'][dimension].items():
            for method, sample in group.items():
                q = sample['quality']
                if q:
                    print(label, method, sample['completed'], q['pairwise']['f1'], q['alerts']['timely']['f2'])
PY
```

### Подготовка парного запуска LLM

Для проверки подключения выбраны
[GigaChat BF16, MIT](https://huggingface.co/ai-sage/GigaChat3-10B-A1.8B-bf16/tree/e228ea050cb113895d0de53fdba39dab138e63e3)
и [Gemma 31B, Apache-2.0](https://huggingface.co/google/gemma-4-31B-it/tree/842da3794eaa0b77d5f08bae87a17459d91ff475).
Указанная ревизия Gemma относится к будущей проверке.
Обе конфигурации используют один промпт и `array-v3`, одинаковое окно
и лимит ответа. Историческая Gemma использовала другой контракт.
Проверены конфиги и выборка без обращения к серверам инференса.
Размеры файлов safetensors составляют 21,38 и 58,25 ГиБ соответственно.
Для оценки памяти при работе потребуется измерить также кэш и накладные расходы.

```bash
for model in gigachat gemma; do
  for mode in gold real-ner; do
    $py tools/run_linker_benchmark.py --package "$base" --split validation --mode "$mode" \
      --api-config "configs/linker-$model-array-v3.example.json" --deployment-id offline-config-check \
      --session-workers 4 --run "$out/dry-$model-$mode" --dry-run
  done
done
$py - <<'PY'
import json, urllib.request
for model, revision in [
    ('ai-sage/GigaChat3-10B-A1.8B-bf16', 'e228ea050cb113895d0de53fdba39dab138e63e3'),
    ('google/gemma-4-31B-it', '842da3794eaa0b77d5f08bae87a17459d91ff475'),
]:
    url = f'https://huggingface.co/api/models/{model}/revision/{revision}?blobs=true'
    with urllib.request.urlopen(url, timeout=30) as response:
        info = json.load(response)
    size = sum(f['size'] for f in info['siblings'] if f['rfilename'].endswith('.safetensors'))
    print(info['sha'], info['cardData']['license'], size / 2**30)
PY
```
