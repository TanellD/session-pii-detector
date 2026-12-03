# Runpod: текущий контракт и история экспериментов

## Текущее состояние

Финальный эксперимент **завершён**: GigaChat прошёл полный validation и test со строгим `array-v3`, после validation зафиксированы собственные веса и пороги. Сравнение сделано с сохранёнными ответами Gemma; повторно Gemma не запускалась. Основной источник — [итоговый отчёт от 3 декабря](../experiments/2026-12-03-gigachat-array-v3-full.md), а не ранний test от 2 декабря.

Экспериментальные Pod удалены. `base_url` в старых `configs/linker-runpod-*.json` служат происхождению запусков и не являются действующими подключениями. Они не должны автоматически использоваться для нового эксперимента.

Для запуска текущего сервиса используйте [актуальную инструкцию MVP](mvp-current.md). Она описывает:

- шаблон `configs/linker-gigachat-array-v3.example.json` без адреса удалённого Pod;
- read-only подключение своего JSON через `compose.linker.yaml`;
- политики `configs/runtime-risk-gemma-validation-joint.json` и `configs/runtime-risk-gigachat-validation-joint.json` с весами и порогами из замороженного validation;
- различие теста API, модельного запуска и воспроизведения качества по сохранённым ответам.

Перед новым прогоном задайте новый endpoint и отдельный каталог артефактов, сохраните исходные prompt/схему/версию модели, проверьте доступность и согласованный объём запросов. Само наличие старого конфига не означает наличие работающего сервера или разрешение создавать новый платный Pod.

Офлайн-проверка готового локального benchmark-пакета и финального шаблона, без ключа и HTTP:

```powershell
python -X utf8 tools/run_linker_benchmark.py --package data/benchmark --split validation --api-config configs/linker-gigachat-array-v3.example.json --deployment-id offline-config-check --session-workers 4 --run data/experiments/gigachat-array-v3-preflight --dry-run
```

`data/benchmark` должен содержать распакованный общий пакет. Для нового inference-прогона создавайте отдельный каталог и свою копию конфига; dry-run не доказывает совместимость сервера. Калибровку выполняйте только на validation. Новый test не используется для подбора промпта или политики.

## Архив подготовки и ранних прогонов

Всё ниже сохранено как хронология первоначального плана и первого test. Упоминания «следующего прогона», совместного запуска Gemma/GigaChat, старых Pod, тарифов и будущего удаления относятся к тому этапу. Они не задают текущий план, доступность, стоимость или конфигурацию завершённого array-v3-прогона. Текущая точка входа указана выше.

### Исходный план Gemma 31B и GigaChat 3 Lightning

Контракт готов в `src/session_pii/gemma_linker.py`: обычный Chat Completions
HTTP API и строгая JSON-схема назначения владельцев. Runpod здесь предоставляет
GPU Pod, на котором работает vLLM; управляющий API Runpod и `/runsync` Serverless
этот клиент не используют. Аккаунт подключён; для GigaChat test создан Pod
`76i5cexg1ywflv` с A40. Прогон завершён, Pod удалён. Ответы и метрики сохранены
локально; [итоговый отчёт](../experiments/2026-12-02-runpod-gigachat-test.md).

## План следующего прогона: test и параллельные сессии

Большой прогон Вовы из PR53 использовал `validation`, а не `test`:
`outputs/review-team-2026-12-02/pr53/docs/experiments/2026-12-01-caila-long-benchmark-results.md`.
Следующий прогон только GigaChat направлен на `test` этого же пакета. Это новый сплит
для опубликованного большого прогона Вовы, но уже просмотренный в прежних
экспериментах команды; он не является новым независимым подтверждением.
Политика должна быть выбрана на validation и заморожена до test.

`--session-workers 4` запускает независимые сессии параллельно. Внутри каждой
сессии сообщения остаются последовательными, состояние людей и история
не разделяются. Один HTTP-клиент на сессию позволяет не упереться в его
локальный semaphore с лимитом 1; общий предел задаёт число session-workers.
Предсказания, ошибки и ответы сохраняются по мере выполнения. Resume требует
того же конфига и числа воркеров. Клиентский кэш ответов нельзя использовать
как измерение скорости инференса.

Пример предварительной проверки без API из этого рабочего дерева:

```powershell
& ../session-adapter-integration/.venv-gliner/Scripts/python.exe -X utf8 tools/run_linker_benchmark.py --package ../session-adapter-integration/data/experiments/cheap-linker-benchmark-v1-2026-11-26 --split test --api-config configs/linker-runpod-gemma31.json --deployment-id planned-bf16 --session-workers 4 --run data/experiments/runpod-gemma31-test-c4 --dry-run
```

По уточнению пользователя: только GigaChat3 на test, без повторного Gemma,
отдельного прогрева и нагрузочной матрицы. Основная цель — ответы и качество;
скорость собирается дополнительно в том же прогоне при session-workers=4.
Первый HTTP-запрос отмечается отдельно; p50/p95/p99 включают первые запросы.
Измеряются attempt/response RPS, успешные сессии/с, ошибки и покрытие.
Это клиентская скорость линкера на сохранённом NER, не latency всего сервиса.
Веса и пороги не подбираются на test; используется фиксированная baseline-policy.

Для плотного конечного прогона предпочтителен один Pod с последовательной
сменой моделей; Serverless полезен для последующих нерегулярных запусков.
Он также оплачивает cold start и idle timeout, не только генерацию:
[официальный биллинг](https://docs.runpod.io/serverless/pricing).
Для Serverless план: workers min=0, max=1, один фиксированный GPU-класс,
OpenAI-совместимый маршрут worker-vLLM, непрерывная очередь сессий.
Совместимость обеих архитектур и json_schema проверяется пилотом.
Одобрен общий лимит $40. Создан Pod `76i5cexg1ywflv`, A40 48 GB,
EU-SE-1, тариф GPU из create/read-back $0.59/ч. Выбрана BF16-модель
`ai-sage/GigaChat3-10B-A1.8B-bf16`, revision
`e228ea050cb113895d0de53fdba39dab138e63e3`. Начальная vLLM 0.32.0
не прочитала конфиг (int вместо float routed_scaling_factor);
выбрана vLLM 0.11.2 из инструкции авторов модели. После эксперимента Pod удаляется.

## Формат HTTP-запроса

`POST /v1/chat/completions`, `Authorization: Bearer <ключ>`.
`GemmaLinker.request` добавляет неизменный system prompt, JSON с текущим
сообщением, прошлыми сообщениями, кандидатами и собственными известными профилями.
Gold, будущие сообщения и ожидаемый алерт модели не передаются.

Внешний envelope — `choices[0].message.content`, содержащий строку JSON;
`finish_reason` должен быть `stop`. Внутри:

```json
{"assignments":[{"candidate_id":"c1","owners":["new:1"],"service_contact":false}]}
```

Ровно одна запись на кандидата. Существующие владельцы берутся из known_people,
`new:N` обозначает нового человека, пустой owners — неизвестного; несколько ID —
совместную принадлежность. Нельзя менять типы/границы или назначать владельца
служебному контакту. Проверяется и синтаксис, и семантика, без автоматического
исправления ответа или скрытого fallback. Модель не выполняет новый NER.

См. [полный контракт](gemma-linker-baseline.md),
[общий benchmark](../data/cheap-linker-benchmark.md).

## Подготовка Pod

Один A100/H100 с памятью 80 GB, модели запускаются **по очереди**. Начальная
спецификация, не измеренный минимум: Linux, примерно 128 GB RAM, 200–250 GB SSD.
Установить совместимую с обеими архитектурами версию vLLM и зафиксировать её.
Не считать команду с непроверенной latest-сборкой воспроизводимым окружением.
Сохранить HF commit каждой модели, версию vLLM, CUDA, GPU и параметры запуска.
Указывать проверенный HF commit в `--revision`; placeholder ниже нужно заменить.

Ключ `RUNPOD_LLM_API_KEY` хранится только в локальном `.env` и секретном
окружении Pod. В Git, команды с буквальным значением, логи и конфиги его не писать.
На Pod перед запуском из уже заданной секретной переменной:

```bash
export VLLM_API_KEY="$RUNPOD_LLM_API_KEY"
vllm serve google/gemma-4-31B-it \
  --revision <GEMMA_HF_COMMIT> \
  --host 127.0.0.1 --port 8000 --dtype bfloat16 \
  --max-model-len 8192 --max-num-seqs 2 \
  --gpu-memory-utilization 0.92 --generation-config vllm
```

После Gemma остановить именно её сервер и запустить GigaChat:

```bash
vllm serve ai-sage/GigaChat3-10B-A1.8B-bf16 \
  --revision <GIGACHAT_HF_COMMIT> \
  --host 127.0.0.1 --port 8000 --dtype bfloat16 \
  --max-model-len 8192 --max-num-seqs 2 \
  --gpu-memory-utilization 0.92 --generation-config vllm
```

Числа в этих командах — исходный конфиг пилота, не измеренные требования.
Контекст/память, chat template, режим thinking и поддержку json_schema проверяют
на пилоте. При изменении параметров создать новый запуск для обеих моделей.
Сервер не должен молча обрезать вход или выдавать reasoning вместо assignments.

## Подключение с рабочего компьютера

Использовать **прямой TCP SSH** из Connect у Pod с поддержкой port forwarding,
а не только браузерный терминал или SSH gateway без проброса портов:

```powershell
ssh -N -L 18000:127.0.0.1:8000 -p <SSH_PORT> root@<POD_IP>
```

Туннель остаётся в отдельном терминале. HTTP-порт модели публично открывать
не требуется. Клиент обращается к localhost, а SSH шифрует удалённое соединение.
При выборе Runpod HTTP proxy нужен другой base_url с HTTPS и отдельная проверка
защиты всех inference routes; `--api-key` vLLM защищает не каждый маршрут сервера.

Готовые конфиги: `configs/linker-runpod-gemma31.json` и
`configs/linker-runpod-gigachat3.json`. Общие prompt, schema, лимит ответа,
окно контекста и политика; меняется только model. Максимальный ответ увеличен
до 4096 у обеих моделей: это новый парный опыт, не неизменённый исторический
Gemma-прогон с лимитом 1024 и не побитовое воспроизведение неизвестной сборки Caila.

## Проверка и запуск benchmark

Команды ниже — из корня worktree `outputs/pr54-common-linker-results`.
Локальный Python с сервисными зависимостями уже существует в соседнем worktree.
Подготовленный пакет содержит зафиксированные выходы regex + GLiNER; на GPU Pod
достаточно весов LLM. Ни датасет целиком, ни эталон загружать на Pod не нужно.

```powershell
$py='../session-adapter-integration/.venv-gliner/Scripts/python.exe'
$package='../session-adapter-integration/data/experiments/cheap-linker-benchmark-v1-2026-11-26'
$config='configs/linker-runpod-gemma31.json'
# Для GigaChat поменять config, deployment и имя run.
$deployment='gemma31-<HF_COMMIT>-vllm-<VERSION>-bf16-8k'

& $py -X utf8 tools/run_linker_benchmark.py --package $package --split validation --mode real-ner --api-config $config --deployment-id $deployment --limit 30 --run data/experiments/runpod-gemma31-pilot --dry-run
& $py -X utf8 tools/run_linker_benchmark.py --package $package --split validation --mode real-ner --api-config $config --deployment-id $deployment --limit 30 --run data/experiments/runpod-gemma31-pilot --env-file ../../.env
```

`--dry-run` проверяет контрольные суммы и параметры, не вызывает API, не требует
ключа и не создаёт каталог результатов. Он не проверяет доступность Pod и
совместимость конкретной версии vLLM с моделью.
`--limit 30` означает первые сессии, не стратифицированную оценку качества.
Для второй модели использовать тот же limit и отдельный run.

После успешного пилота — полный validation в **новый** каталог:

```powershell
& $py -X utf8 tools/run_linker_benchmark.py --package $package --split validation --mode real-ner --api-config $config --deployment-id $deployment --run data/experiments/runpod-gemma31-validation --env-file ../../.env
```

Продолжение: та же команда с `--resume`. Для независимого замера времени нужен
новый run: ответы в кэше не являются новыми измерениями latency. Любые изменения
весов, backend, endpoint, dtype, prompt, конфигов или выбранных сессий требуют
новой identity/каталога. deployment-id — объявленный оператором идентификатор;
runner не может самостоятельно доказать, что за endpoint действительно эти веса.

Пересчёт сохранённого результата без API:

```powershell
& $py -X utf8 tools/run_linker_benchmark.py --run data/experiments/runpod-gemma31-validation --report-only
```

Результаты: `baseline-metrics.json`, `predictions/`, `failures/`,
`api-response-cache/`, `identity.json`. В кэше — тела запросов и ответов,
без HTTP-заголовков/ключей; всё под игнорируемым data/. Публиковать покрытие и
ошибки вместе с условными pairwise и метриками алертов.
Тайминги здесь — последовательные HTTP-вызовы линкера, не RPS всего сервиса
под нагрузкой. Политика baseline фиксирована: этот этап сам не подбирает веса.
Затем отдельно калибровать каждую модель на validation и заморозить выбор для test;
не считать baseline-прогон test раздельно откалиброванным результатом.

## Источники

- [vLLM на Runpod](https://docs.vllm.ai/en/stable/deployment/frameworks/runpod/).
- [Structured outputs](https://docs.vllm.ai/en/stable/features/structured_outputs/).
- [Ограничения API-key защиты vLLM](https://docs.vllm.ai/en/stable/usage/security/).
- [Gemma 4 31B](https://huggingface.co/google/gemma-4-31B-it).
- [GigaChat 3 Lightning BF16](https://huggingface.co/ai-sage/GigaChat3-10B-A1.8B-bf16).
