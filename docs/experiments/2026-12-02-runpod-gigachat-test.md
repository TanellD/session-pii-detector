# Эксперимент: GigaChat3 BF16 на общем test

- Дата / автор: 2026-12-02, команда проекта.
- Issue: продолжение сравнения линкеров PR53, задача #50.
- Гипотеза: получить назначения владельцев на test и дополнительно измерить
  клиентский HTTP round-trip линкера без отдельного прогрева.
- Статус: завершён с ошибками отдельных сессий; Pod удалён,
  последующий `list-pods` вернул пустой список.

## Настройка

- Данные: synthetic-only `cheap-linker-benchmark-v1-2026-11-26`, test,
  manifest SHA256 `f7d0ad2d07d9d3e68477c31877c389e549b63982f8e3fdc2057a8729ec9179f6`.
- Детектор: сохранённые regex + GLiNER v2, `real-ner`.
- Политика: `baseline-policy.json` из пакета; веса/пороги не настраиваются на test.
- Коммит: 845138e + незакоммиченный API runner с session-workers и timing.
- Модель: `ai-sage/GigaChat3-10B-A1.8B-bf16`, revision
  `e228ea050cb113895d0de53fdba39dab138e63e3`, BF16 без квантования и MTP.
- Backend: `vllm/vllm-openai:v0.11.2`, по инструкции авторов модели.
- Железо: NVIDIA A40 48 GB, EU-SE-1, host CUDA 13.2;
  Pod `76i5cexg1ywflv`. GPU-каталог/create/read-back дают $0.59/ч;
  итоговая стоимость, включая диск, берётся из биллинга после завершения.
- Лимит пользователя: $40, один Pod с удалением по окончании эксперимента.
- Конфиг: max_model_len=8192, max_num_seqs=4, GPU memory utilization=0.90,
  prefix caching включён; session-workers=4, max_tokens=4096, context_messages=3.
- Секрет `RUNPOD_LLM_API_KEY` только в `.env` и окружении Pod.

## Команды

Из этого рабочего дерева, после готовности API:

```powershell
& ../session-adapter-integration/.venv-gliner/Scripts/python.exe -u -X utf8 tools/run_linker_benchmark.py --package ../session-adapter-integration/data/experiments/cheap-linker-benchmark-v1-2026-11-26 --split test --mode real-ner --api-config configs/linker-runpod-gigachat3-live.json --deployment-id gigachat3-e228ea0-vllm0112-bf16-a40-c4 --session-workers 4 --run data/experiments/runpod-gigachat3-test-20261202 --env-file ../../.env
```

Без повторных запросов, после прогона:

```powershell
& ../session-adapter-integration/.venv-gliner/Scripts/python.exe -X utf8 tools/run_linker_benchmark.py --run data/experiments/runpod-gigachat3-test-20261202 --report-only
& ../session-adapter-integration/.venv-gliner/Scripts/python.exe -X utf8 tools/report_runpod_test.py --run data/experiments/runpod-gigachat3-test-20261202 --gemma-run ../../data/experiments/linker-calibrated-heldout-final-2026-12-01
```

## Результаты

Все числа ниже воспроизводятся двумя командами выше из сохранённых артефактов.

| Показатель | Результат |
|---|---:|
| Сессий с сохранённым исходом | 480/480 |
| Успешно завершено | 274/480 = 57,08% |
| Ошибки сессий | 206/480 = 42,92% |
| HTTP-вызовы / полученные ответы | 896 / 896 |
| Клиентский wall time основного прогона | 479,635 с |
| HTTP response RPS | 1,868 |
| HTTP p50 / p95 / p99 | 1,755 / 3,946 / 6,578 с |
| Первый запрос | 6,444 с |
| Pairwise F1 на своих успешных сессиях | 85,83% |
| F2-timely при фиксированной baseline-policy, успешные сессии | 69,62% |

RPS включает семантически неверные HTTP-ответы. Это скорость фактически
выполненных вызовов, а не throughput полностью корректного сервиса: после
первой ошибки сессия прерывается, оставшиеся сообщения не обрабатываются.
Нагрузочная матрица и отдельный прогрев не выполнялись. Startup исключён из
wall time; первые реальные запросы включены. Квантили nearest-rank.
TP/FP/FN timely = 66/16/32; условный pairwise TP/FP/FN = 109/10/26.
Pairwise охватывает 307 упоминаний с известным владельцем; 47 неизвестных
исключены, всего совпало 354 из 700 gold-упоминаний успешной части.

Историческая Gemma завершила 443/480 сессий; общая успешная часть — 257.
`report_runpod_test.py` проверяет полное совпадение gold и берёт одинаковые
точные NER-спаны. На этом срезе pairwise F1: GigaChat 85,97%, Gemma 100%;
TP/FP/FN: 95/10/21 против 116/0/0. Покрытие среза — 274 упоминания
с известным владельцем, ещё 43 исключены как gold-неизвестные.
Это условное сравнение на успешной части, не результат Gemma 100% на всём test.
Алерты напрямую не сравниваются: историческая Gemma имела свою калибровку,
GigaChat здесь использует baseline-policy без подбора на test.

| Family | Успешно / всего | Pairwise F1 своих успешных |
|---|---:|---:|
| club | 38/96 | 86,49% |
| printing | 27/96 | 88,89% |
| relocation | 83/96 | 85,71% |
| storage | 81/96 | 86,21% |
| studio | 45/96 | 84,00% |

Состав успешных частей отличается: близкий F1 скрывает низкое покрытие
printing и club. Family — сценарий корпуса, не отдельный тип атрибута.

После удаления Pod биллинг пока не вернул строк расходов (recordCount=0);
это не подтверждённый бесплатный запуск. Тариф GPU $0.59/ч подтверждён
create/get, точное списание не заявляется.

## Анализ ошибок

Offline-разбор сохранённых запросов:

```powershell
& ../session-adapter-integration/.venv-gliner/Scripts/python.exe -X utf8 tools/diagnose_runpod_contract.py --run data/experiments/runpod-gigachat3-test-20261202
```

Из 178 ошибок покрытия 169 вызваны пустым assignments, 9 — частичным.
142 ошибки покрытия возникли при одном кандидате; 167 из всех 206 ошибок
сессий — на первом сообщении. В schema отсутствуют minItems/maxItems,
так что пустой массив разрешён, хотя prompt и последующий валидатор требуют
записи на каждого кандидата. У 15 ошибок service_contact: 11 назначений
организаций как служебных контактов, 4 телефона с одновременным owners.
Оба ограничения также не отражены в динамической schema.
Всего 199 конечных ошибок линкера на 896 вызовов; 7 других отказов относятся
к нормализации. Новые модельные запросы для диагностики не выполнялись.
См. [причины и варианты исправления](../insights/2026-12-02-gigachat-empty-assignments.md).

Первоначальный образ 0.32.0 не стартовал из-за несовместимости конфига
`routed_scaling_factor`; он не получил test-запросов. Оба сбойных старта
остановлены, выбран авторский backend 0.11.2. Подробности в
[заметке](../insights/2026-12-02-gigachat-vllm-version.md).

## Вывод и следующий шаг

Получены все исходы на test, назначения и ошибки сохранены локально;
Pod удалён. Ошибки сессий: 178 пропусков кандидатов, 15 неверных служебных
контактов, 4 неизвестных person ID, 2 незавершённые генерации,
7 ошибок нормализации пересечений. Последние не являются отказами модели;
ранняя ошибка линкера может скрывать более позднюю ошибку NER/нормализации.
Скорость не является метрикой latency сервиса по
`docs/kb/latency-budget.md`: NER сохранён, сеть и внешняя LLM здесь включены.
Gemma повторно не запускается; её историческая скорость на другом backend
не сравнивается с A40. Новая локальная сборка GigaChat не объявляется точной
копией Caila: версия весов и точность Caila неизвестны.
