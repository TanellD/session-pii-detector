# Session PII — сессионная детекция ПДн

Исследовательский MVP для русского текстового чата. После каждого сообщения пользователя сервис извлекает атрибуты, связывает их с людьми, накапливает факты сессии и определяет момент первого алерта по заданной политике.

## Запуск с профилями

В актуальной ветке `docker compose up --build -d --wait --wait-timeout 600` запускает GLiNER NER + regexp и локальный GLiNER 2.5 с дообученной головой, профилями и политикой риска из одного проверенного комплекта. Сначала [подготовьте модели и проверьте пути](docs/api/profile-runtime.md). Веса хранятся отдельно от Git. Внешний LLM API не нужен.

Проверка сервиса — `python tools/smoke_profile.py`. Для пилота рекомендуем наблюдение без блокировки. [Результаты эксперимента](docs/experiments/2026-12-17-final-linker-v2.md) получены до интеграции и не заменяют повторную оценку текущего API.

## Быстрая проверка main без весов

Из корня репозитория при работающем Docker выполните команды в PowerShell. Для этой проверки выберите свободный локальный порт.

```powershell
$env:PII_HOST_PORT='8020'
$env:PII_DETECTOR_MODE='regex'
$env:PII_LINKER_MODE='bypass'
$env:PII_LINKER_FALLBACK='error'
$env:PII_DOCKER_TARGET='runtime'
$env:PII_RISK_POLICY='/app/configs/runtime-risk-policy.json'
docker compose -p pii-mvp -f compose.runtime.yaml up --build -d --wait --wait-timeout 240
python -X utf8 tools/smoke_service.py --base-url http://127.0.0.1:8020 --expect-adapter
docker compose -p pii-mvp -f compose.runtime.yaml down
```

Ожидается `coverage_complete=false`. Этот сценарий проверяет регулярные выражения, порядок, повтор запроса и первый алерт. Для проверки владельцев используйте [запуск с профилями](docs/api/profile-runtime.md). Инструкцию для агента можно открыть напрямую в [SKILL.md](skills/session-pii-mvp/SKILL.md).

## Данные и результаты после MVP

- [Датасет на Hugging Face](https://huggingface.co/datasets/tanellD/session-pii-dataset) — укажите `diverse_v2` для основной выборки и `workshops_v2` для длинных диалогов. Без имени конфигурации загрузится архивный `sessions`. [Пример загрузки и проверки](docs/data/huggingface-release.md).
- [Чекпоинт после MVP](deliverables/03-improvements-2026-12-15/README.md) · [Сравнение линкеров](docs/experiments/2026-12-17-final-linker-v2.md) · [Проверка Docker и API](docs/experiments/2026-12-17-profile-http.md).
- [Черновик статьи для Хабра](docs/project/drafts/habr-session-pii.md) и [ошибка разделения двух владельцев](docs/insights/2026-12-17-profile-owners.md).

## Релиз MVP

[Релиз MVP](https://github.com/TanellD/session-pii-detector/releases/tag/v0.1.0-mvp) · [Презентация и источники метрик](deliverables/03-mvp-2026-12-04-v5/README.md) · [Запуск и выбор режима](docs/api/mvp-current.md)

Собран HTTP runtime v2: regex + GLiNER, адаптер v2, линкер, память сессии и механизм риска. Опубликован синтетический [session-benchmark-2400-v5](https://huggingface.co/datasets/tanellD/session-pii-dataset). Завершён GigaChat array-v3 на validation/test, выполнены сравнение с сохранённой Gemma и отдельная калибровка весов классов риска и порогов для каждой модели на validation.

Ограничения: только русский текст и сообщения `role=user`; состояние одного процесса, одна реплика и один worker. Маскирование, мультимедиа и агентные форматы вне MVP. Синтетический набор не прошёл независимое человеческое ревью; метрики успешных срезов не подтверждают качество на реальном трафике. Для экспериментальной сборки есть [короткий нагрузочный тест](docs/experiments/2026-12-17-checkpoint-length-http.md).

## Проверка без моделей на теге MVP

Нужны Docker Engine и Compose. Для воспроизводимой версии клонируйте релизный тег; для разработки используйте актуальный `main`. Windows PowerShell:

```powershell
git clone --branch v0.1.0-mvp https://github.com/TanellD/session-pii-detector.git
cd session-pii-detector
$env:PII_HOST_PORT='8020'
$env:PII_DETECTOR_MODE='regex'
$env:PII_LINKER_MODE='bypass'
$env:PII_RISK_POLICY='/app/configs/runtime-risk-policy.json'
docker compose -p pii-mvp up --build -d --wait --wait-timeout 240
Invoke-RestMethod http://127.0.0.1:8020/readyz
python -X utf8 tools/smoke_service.py --base-url http://127.0.0.1:8020 --expect-adapter
```

Этот блок команд предназначен для тега `v0.1.0-mvp`. В main используйте блок быстрой проверки выше. Python 3.11+ нужен для smoke. Swagger: http://127.0.0.1:8020/docs. На Linux/macOS задавайте переменные через `export`.

Это проверка API, состояния и regex без внешних API; полнота анализа ограничена. Для GLiNER, Gemma и GigaChat нужны отдельные настройки по [актуальной инструкции](docs/api/mvp-current.md). После проверки остановите свой экземпляр: `docker compose -p pii-mvp down`. Перезапуск теряет сессии.

## Документация и результаты

| Задача | Страница |
|---|---|
| Запустить и проверить MVP | [Инструкция](docs/api/mvp-current.md), [skill](skills/session-pii-mvp/SKILL.md) |
| Подключить модели, разобраться с API и таймингами | [Docker runtime v2](docs/api/docker-service-v2.md) |
| Посмотреть результаты и рассказ к презентации | [Финальная презентация v5](deliverables/03-mvp-2026-12-04-v5/README.md) |
| Понять метрики и ограничения сравнения | [Протокол](docs/kb/metrics.md), [срезы презентации](docs/experiments/2026-12-03-mvp-metric-slices.md) |
| Получить данные | [Hugging Face](https://huggingface.co/datasets/tanellD/session-pii-dataset), [описание выпуска](docs/data/huggingface-release.md) |
| Изучить правила разметки и классы | [ТЗ разметки](docs/data/annotation-guidelines.md), [классы](docs/data/annotation-class-fields.md), [формат](docs/data/schema.md) |
| Узнать вклад команды и следующие шаги | [Команда](docs/project/team.md), [roadmap](docs/project/roadmap.md) |
| Найти исследования и старые эксперименты | [База знаний](docs/index.md) |
| Внести изменения | [CONTRIBUTING.md](CONTRIBUTING.md), [AGENTS.md](AGENTS.md) |

Политики содержат веса классов и пороги, риск не является вероятностью. Проверка происхождения политик: `python -X utf8 tools/export_mvp_risk_policies.py --check`. Числа презентации: `python -X utf8 tools/build_mvp_v5_presentation.py --print-evidence`; пересчёт из raw-кешей описан в отчётах.

## Следующие шаги

- [Согласовать черновик статьи с ментором](https://github.com/TanellD/session-pii-detector/issues/57).
- Независимо проверить разметку и повторно измерить качество текущей сборки на новых сессиях.
- Для оценки длительной нагрузки проверить очередь при фиксированной интенсивности входящих запросов.

## Данные, ключи и лицензии

В Git хранятся код, конфиги, документация и синтетические регрессионные примеры. Содержимое `data/`, raw-ответы моделей, веса и `.env` не коммитятся. Реальные ПДн запрещены: [ADR-0002](docs/decisions/0002-no-real-pii.md).

Для быстрого старта ключи не нужны. Для внешних API создайте `.env` из `.env.example`, если файла ещё нет; секреты храните только локально. Новые обращения к моделям запускаются явно. Python/Uvicorn не загружает `.env` автоматически; порядок передачи ключа описан в инструкции запуска.

Код: [MIT](LICENSE-MIT) или [Apache-2.0](LICENSE-APACHE). Опубликованный датасет: CC BY 4.0 с указанием авторства.

<details>
<summary>Исследовательский калькулятор и сохранённый пилот разметки</summary>

Это отдельный исследовательский инструмент, а не запуск HTTP-сервиса. Python 3.11+, Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r tools/requirements-annotation.txt
.venv\Scripts\python.exe -X utf8 tools/build_llm_annotation_pilot.py --policy-only --output data/experiments/local-demo
.venv\Scripts\python.exe -X utf8 tools/annotation_contract.py --policy-only --check-cases tests/fixtures/annotation-mvp-cases.json
.venv\Scripts\python.exe -X utf8 tools/export_annotation_context.py --output data/reference/annotation-llm-context.json
```

На Linux/macOS используйте `.venv/bin/python`. Ключи и скачивание данных для демо не нужны. В `data/experiments/local-demo/` появятся исходные сессии, сохранённые аннотации, результаты обработчика и манифест. Это воспроизведение сохранённого LLM-прохода, не новая генерация.

Режим `--policy-only` использует правила и коэффициенты конфига без локальных файлов справочников; отсутствующая статистика остаётся неизвестной. Полный численный режим и проверка своей сессии описаны в [инструкции](docs/data/annotation-workflow.md).

Браузерный калькулятор: `.venv\Scripts\python.exe -X utf8 tools/annotation_calculator.py --policy-only`, затем откройте `http://127.0.0.1:8765`. Он проверяет одну JSON-аннотацию или позволяет выбрать сессию из `in-session-annotations.json`; есть также ручной ввод полных атрибутов. Для подключённых локальных справочников запускайте без `--policy-only`.

Калькулятор также [оценивает жителей по строке адреса](docs/project/address-population-estimator.md): квартира — по среднему, МКД — по числу квартир, индивидуальный дом — при подтверждённом типе. Для поиска нужен локальный ключ DaData; средние жилья и работодателя заданы в конфиге.


</details>
