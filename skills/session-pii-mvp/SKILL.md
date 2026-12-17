---
name: session-pii-mvp
description: Запуск, демонстрация, проверка API и диагностика исследовательского MVP Session PII. Используй для локального сервиса, Docker, GLiNER, линкера и тестирования сессионного алерта в этом проекте.
---

# Помощник запуска Session PII MVP

Доведи запрос пользователя до работающего выбранного режима, выполни подходящую проверку и сообщи фактический результат. Если пользователь просит только инструкцию, подготовь команды без запуска. Создание этого скилла само по себе не означает запрос запустить сервис.

## О проекте

Session PII обнаруживает накопление персональных данных в сессии русского текстового чата. После нового сообщения сервис извлекает атрибуты, связывает их с людьми, обновляет накопленные факты и определяет первый момент алерта.

Путь обработки: пользовательское сообщение → regex + GLiNER → адаптер и нормализация → линкер → риск по владельцам → состояние и алерт. Сведения разных людей учитываются раздельно; неизвестный владелец не является общей персоной. Явно общие атрибуты могут иметь нескольких владельцев.

Область MVP: сообщения `role=user`, текст, заданная таксономия; код, логи, tool calls, мультимедиа и автоматическое маскирование вне заявленного сценария. Полный актуальный список классов читай из `configs/annotation-classes.json`, а типы API из `src/session_pii/models.py`: части имени и PERSON, пол, возраст, география, профессия/должность, организация, телефон, email, адрес, паспорт, СНИЛС, ИНН физлица и карта. Сочетания частей имени вычисляются, это не отдельные спановые классы.

Состояние хранится в памяти одного процесса. Перезапуск теряет сессии; несколько независимых workers не образуют общее хранилище. MVP исследовательский, его работа на синтетике не подтверждает промышленный SLO.

## Найди подходящую версию и режим

Все команды ниже выполняются из корня выбранного checkout, где находятся `compose.yaml` и `src/session_pii`. Корень проекта определяй по файлам, а не по расположению установленного скилла. В локальной копии проекта этот файл лежит в `skills/session-pii-mvp/`.

Прочитай `AGENTS.md`, `docs/index.md`, [термины](../../docs/project/glossary.md) и [актуальный запуск MVP](../../docs/api/mvp-current.md). Подробности модели и контейнера находятся в `docs/api/docker-service-v2.md`; `service-scaffold.md` описывает историю каркаса. В установленной отдельно копии скилла разрешай эти пути от корня проекта.

Проверь рабочее дерево и возможности выбранного checkout:

```powershell
git status --short
git rev-parse HEAD
git worktree list
rg -n 'readyz|PII_DETECTOR_MODE|PII_LINKER_MODE' src/session_pii compose.yaml
python tools/smoke_service.py --help
```

Старый checkout может содержать только scaffold: переменные v2 не подключены, `/readyz`, `compose.gliner.yaml` и `--expect-adapter` отсутствуют. Для запуска модели выбери существующий checkout runtime v2 либо подготовь отдельный worktree из доступной подходящей ветки. Не переключай грязный checkout и не заменяй локальные изменения. Наличие переменной окружения не доказывает, что версия сервиса её использует.

| Задача | Режим | Как интерпретировать |
|---|---|---|
| Проверить API, порядок и retry | Scaffold / stub | Сущности могут быть пустыми, анализ неполный |
| Быстрая проверка извлечения без модели | Regex + bypass, runtime v2 | Неполное NER и неизвестные владельцы |
| Проверить модель извлечения | GLiNER + regex + bypass | Качество линковки не проверяется |
| Полный локальный сервис | GLiNER + regex + GLiNER 2.5 с профилями | Нужны том NER, база GLiNER 2.5 и комплект head_profile |
| Проверить внешний линкер | GLiNER + regex + Gemma | Нужны подготовленные веса и доступ к API |

Для запуска по умолчанию на актуальном main используй локальный профильный режим из раздела ниже. Для быстрой проверки без весов используй regex + bypass. Если моделей нет, сообщи об этом и проверь облегчённый режим отдельно. Если задача требует платный API, используй только уже согласованный объём; при отсутствии такого согласования сначала подготовь режим и выясни допустимый объём вызовов. Не создавай GPU-ресурсы ради локальной проверки.

## Выбор локального запуска

Сначала проверь `docker version` и `docker compose version`. Если сервис уже работает на нужном порту, проверь его режим через health/readiness, прежде чем создавать второй экземпляр. При занятом порту выбери свободный и сообщи его; не останавливай неизвестный процесс.

В PowerShell задай свободный порт, отдельное имя проекта и запомни адрес для всех последующих проверок. В новом checkout основной Compose фиксирует `gliner + profile` независимо от переменных `PII_DETECTOR_MODE` и `PII_LINKER_MODE`. Для старого runtime v2 без файла `compose.runtime.yaml` оставлен прежний путь.

```powershell
$env:PII_HOST_PORT='8020'
$project='pii-mvp'
$mvpBase="http://127.0.0.1:$env:PII_HOST_PORT"
$runtimeFile=if (Test-Path compose.runtime.yaml) { 'compose.runtime.yaml' } else { 'compose.yaml' }
```

### Полный локальный режим

Проверь [инструкцию по моделям](../../docs/api/profile-runtime.md), наличие внешнего тома NER, базы и комплекта весов. Для checkout без весов укажи абсолютные пути к ним через `PII_GLINER25_HOST` и `PII_BUNDLE_HOST`. Для нестандартного тома укажи `PII_MODEL_VOLUME`. Не считай пустой каталог комплектом весов. Избегай вывода ключей из Compose.

```powershell
$files=@('-f','compose.yaml')
docker compose -p $project @files up --build -d --wait --wait-timeout 600
if ($LASTEXITCODE -ne 0) { throw 'Compose failed' }
$ready=Invoke-RestMethod "$mvpBase/readyz"
if ($ready.mode -ne 'gliner' -or $ready.linker_mode -ne 'profile' -or $ready.policy_version -ne 'joint-owner-v1') { throw 'Unexpected profile runtime' }
python -X utf8 tools/smoke_profile.py --url $mvpBase
if ($LASTEXITCODE -ne 0) { throw 'Profile check failed' }
```

При наличии актуального образа для этой ревизии можно заменить `--build` на `--no-build`. Для проверки владельцев есть `python -X utf8 tools/smoke_profile.py --url $mvpBase --example`. Не делай вывод о правильности линковки только по тревоге. После проверки переходи к диагностике и завершению, запускать облегчённый режим следом не нужно.

### Быстрая проверка без весов

```powershell
$files=@('-f',$runtimeFile)
$env:PII_DOCKER_TARGET='runtime'
$env:PII_ADAPTER_REVISION='v2'
$env:PII_RISK_POLICY='/app/configs/runtime-risk-policy.json'
$env:PII_LINKER_MODE='bypass'
$env:PII_LINKER_FALLBACK='error'
$env:PII_DETECTOR_MODE='regex'
docker compose -p $project @files up --build -d --wait --wait-timeout 240
if ($LASTEXITCODE -ne 0) { throw 'Compose failed' }
```

Для старого каркаса та же команда Compose запускает только поддерживаемый им режим; переменные v2 не превращают scaffold в regex-сервис. Если нужен только API smoke, это допустимый результат с явно указанным ограничением.

Создай отдельный проект Compose с понятным именем, если существующий проект не выбран пользователем. Сохрани имя, порт и все overlay-файлы для последующих команд. Порт должен оставаться привязанным к localhost, как в проектном Compose.

Если Docker недоступен, используй отдельное Python-окружение. Версию Python сверь с Dockerfile и зависимостями выбранной ревизии; не обновляй глобальное окружение:

```powershell
$env:PII_DETECTOR_MODE='regex'
$env:PII_LINKER_MODE='bypass'
$env:PII_LINKER_FALLBACK='error'
$env:PII_RISK_POLICY=(Resolve-Path configs/runtime-risk-policy.json).Path
python -m venv .venv-service
.venv-service/Scripts/python.exe -m pip install -r requirements-service-test.txt
.venv-service/Scripts/python.exe -m uvicorn session_pii.app:app --app-dir src --host 127.0.0.1 --port $env:PII_HOST_PORT --workers 1 --no-access-log
```

Последняя команда занимает терминал. При запуске агентом сохрани ID процесса/сессии; при `Start-Process` на Windows используй скрытое окно. На Linux используй `.venv-service/bin/python`. Наличие зависимостей API не означает наличие GLiNER или весов.

## Проверка готовности и API для regex + bypass

```powershell
Invoke-RestMethod "$mvpBase/healthz"
$ready=Invoke-RestMethod "$mvpBase/readyz"
if ($ready.mode -ne 'regex' -or $ready.linker_mode -ne 'bypass') { throw 'Unexpected runtime' }
python -X utf8 tools/smoke_service.py --base-url $mvpBase --expect-adapter
if ($LASTEXITCODE -ne 0) { throw 'API check failed' }
```

`/readyz` вызывай только в поддерживающей его версии. `/healthz` подтверждает живой процесс; readiness подтверждает готовность выбранного режима, а не полноту анализа. Swagger: `http://127.0.0.1:8020/docs`.

Smoke проверяет создание сессии, анализ, точный retry и историю. В runtime v2 при ожидаемом извлечении добавь `--expect-adapter`; при модельном режиме увеличь `--timeout` согласно допустимой задержке. Эти аргументы сначала проверь через `--help`. Для запуска smoke достаточно стандартной библиотеки Python.

Для ручной синтетической демонстрации используй отдельную сессию:

```powershell
$mvpId='synthetic-demo-'+[guid]::NewGuid().ToString('N')
$mvpSession=Invoke-RestMethod -Method Post -Uri "$mvpBase/v1/sessions" -ContentType application/json -Body (@{session_id=$mvpId}|ConvertTo-Json)
$mvpRequest=@{
    session_id=$mvpId
    session_epoch=$mvpSession.session_epoch
    expected_state_version=$mvpSession.state_version
    message=@{message_id=1;role='user';text='Моя почта demo@example.invalid.'}
}|ConvertTo-Json -Depth 5
$mvpResult=Invoke-RestMethod -Method Post -Uri "$mvpBase/v1/analyze" -ContentType application/json -Body ([Text.Encoding]::UTF8.GetBytes($mvpRequest))
$mvpResult
```

Следующее сообщение использует прежний epoch, новую `state_version` из ответа и следующий последовательный `message_id`. В одной сессии отправляй сообщения по порядку. Точный повтор запроса не должен дублировать факты. Для новой демонстрации создай новый ID либо выполни reset с актуальными epoch/version. Не обещай конкретный алерт на этом email: он зависит от режима, владельца и политики риска.

Смотри `entities`, `verdict.coverage_complete`, `incomplete_reasons`, `session_alert` и `first_alert_message_id`. Отсутствие алерта при неполном анализе не подтверждает безопасность текста. Сверяй поля с текущим `/openapi.json`; не используй исторический draft API вместо работающего контракта.

## GLiNER и модельный линкер

Этот раздел выполняй только для запрошенного модельного режима.

**GLiNER.** Следуй разделу подготовки и переноса модели в `docs/api/docker-service-v2.md`. Нужны зафиксированные веса, backbone и manifest; при переносе абсолютный путь backbone должен соответствовать контейнеру. Используй `tools/relocate_prepared_model.py` для отдельной копии, не меняй экспериментальный оригинал. Подготовленный каталог/volume не входит в git и не перезаписывается без проверки.

После подготовки внешнего volume из документации:

```powershell
$files=@('-f',$runtimeFile,'-f','compose.gliner.yaml')
$env:PII_LINKER_MODE='bypass'
$env:PII_RISK_POLICY='/app/configs/runtime-risk-policy.json'
docker compose -p $project @files up --build -d --wait --wait-timeout 240
```

Сохраняй оба `-f` при дальнейших командах. Проверь фактический `mode=gliner` и smoke с `--expect-adapter`. Старт v2 включает штатный прогрев; для измерений указывай это условие.

**Gemma.** Проверь `configs/linker-gemma-baseline.json`, поддерживаемые настройки в `src/session_pii/linker_runtime.py` и документацию API. Runtime v2 использует `RADEON_API_KEY`; выбирай базовый файл из `$runtimeFile` и нужные overlay. Не подставляй HF/Runpod-ключ вместо него. Ключ хранится только в игнорируемом `.env` и передаётся предусмотренным Compose способом. Не выводи `.env`, `docker inspect` с окружением или развёрнутый `docker compose config`, где может оказаться ключ.

Для воспроизведения зафиксированной политики Gemma используй `configs/runtime-risk-gemma-validation-joint.json`, GigaChat array-v3 — `configs/runtime-risk-gigachat-validation-joint.json`; источник проверяется `python tools/export_mvp_risk_policies.py --check`. Оба файла включены в образ. `runtime-risk-tuned-validation.json` является историческим предварительным кандидатом. Стандартная политика сохраняется, если пользователь не выбрал другую конфигурацию.

**GigaChat array-v3.** Текущий клиент уже поддерживает строгую схему. Возьми шаблон `configs/linker-gigachat-array-v3.example.json`, создай локальную копию с доступным endpoint и передай её через `compose.linker.yaml` по актуальной инструкции. Имя режима `gemma` обозначает общий адаптер, фактическая модель определяется JSON. Ключ берётся из `RUNPOD_LLM_API_KEY`. Адреса удалённых Pod в старых `linker-runpod-*` — исторические; они не являются готовым подключением.

Выбери `PII_LINKER_MODE=gemma` и пересоздай свой сервис с теми же overlay. Переменная терминала имеет приоритет над `.env`: оставшийся `bypass` нужно явно заменить. По умолчанию сохраняй `PII_LINKER_FALLBACK=error`; режим `unknown` меняет поведение ошибок и должен быть указан в отчёте. Не считай bypass настоящим линкером и не называй запуск модели Gemma экспериментом GigaChat. Новый провайдер требует проверки контракта и одной согласованной контрольной сессии.

## Тесты и измерения

Для проверки API и состояния в окружении тестовых зависимостей:

```powershell
.venv-service/Scripts/python.exe -X utf8 -m unittest discover -s tests/service -v
```

Unit-тесты с подставными компонентами не заменяют smoke работающей модели. При запросе измерить качество читай [протокол метрик](../../docs/kb/metrics.md), выбери имеющийся оценщик по `--help`, зафиксируй версию данных, политику риска, модель/промпт и успешность обработки. Порог и веса подбираются на validation, test служит оценке. Не записывай данные из `data/` в git.

Для нагрузки сначала найди существующий генератор в выбранной ревизии (`rg --files tools benchmarks`), изучи его `--help` и входной формат. Не выдумывай имя или флаги скрипта. Если генератора нет, сообщи это и подготовь его отдельно только по запросу на нагрузочный тест. Соблюдай выбранные пользователем длительность, параллельность и условия прогрева; фиксируй профиль, ошибки, RPS, latency и процентили. Сравнивай одинаковые режимы: нагрузка без линкера не является производительностью полного сервиса.

В runtime v2 используй `Server-Timing` для стадий и клиентское время отдельно. Regex может входить в объединённую стадию `ner`; нулевой отдельный таймер regexp не доказывает отсутствие выполнения. Искусственная задержка bypass не является измерением LLM. Новый эксперимент оформи по шаблону `docs/experiments/`, найденную причину сбоя по `docs/insights/_template.md`.

## Типовые проблемы и завершение

| Симптом | Что проверить |
|---|---|
| `/readyz` возвращает 404 | Старый scaffold или неверный процесс на порту; сверь ревизию и OpenAPI |
| Readiness 503 / модель не стартовала | Логи своего контейнера, volume, manifest, путь backbone и доступную память |
| HTTP 409 | Epoch, версия и порядок сообщений; не повторяй изменённый запрос как точный retry |
| HTTP 410 | Истёкшая/потерянная сессия; создай новую |
| HTTP 413 / 422 | Лимит или несоответствие схеме; исправь запрос, не ослабляй контракт |
| HTTP 502 | Компонент, формат ответа или timeout линкера; состояние не должно коммититься |
| Неполное coverage | Реальный режим, отсутствующий компонент, bypass/fallback; не скрывай причину |

Сохраняй массив `$files` выбранного режима. Диагностика своего Compose-проекта — `docker compose -p $project @files ps` и `docker compose -p $project @files logs --tail 80 pii-service` с теми же overlay. Прежде чем передавать логи в ответ, убедись, что в них нет секретов или исходного текста пользователя. На повторяющейся ошибке конфигурации исправь причину; не запускай бесконечные пересборки и сетевые retry.

Если просили запустить сервис, оставь проверенный процесс работающим и дай адрес. Если запускался временный экземпляр только для теста, останови именно его после проверки. Команда `docker compose -p $project @files down` относится только к проекту, созданному этим запуском; не используй `down -v` и не удаляй общие веса/volumes.

В результате укажи checkout/commit, выбранные детектор и линкер, политику риска, URL, итог smoke/тестов и фактическую полноту. При измерениях добавь условия и путь к артефактам. Если блокирует Docker, веса или ключ, назови конкретную причину и выполни доступные независимые проверки; не объявляй полный сервис успешно запущенным.
