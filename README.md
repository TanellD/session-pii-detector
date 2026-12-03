# Session PII — сессионная детекция ПДн

Исследовательский MVP для русского текстового чата: после каждого сообщения пользователя извлекает атрибуты, связывает их с людьми, накапливает факты сессии и определяет момент алерта по заданной политике.

Рабочая версия правил разметки — `annotation-mvp-v2`. ФИО само по себе не вызывает алерт: применяются согласованные сочетания и численные правила. Пилот разметки не является готовым детектором или доказательством его качества.

**Основное ТЗ: [docs/data/annotation-guidelines.md](docs/data/annotation-guidelines.md). Как пользоваться: [пошаговая инструкция](docs/data/annotation-workflow.md).**

## Критерий успеха
1. Собран набор диалогов с разметкой **момента**, когда сессия становится ПДн.
2. Модуль ловит этот момент: **точность по сессиям** и **задержка в сообщениях**.
3. Время обработки нового сообщения укладывается в **бюджет латенси** по мере роста сессии.

Подробно: [docs/project/brief.md](docs/project/brief.md) · метрики: [docs/kb/metrics.md](docs/kb/metrics.md)

## Навигация

Финальная версия MVP: [презентация, метрики и заметки](deliverables/03-mvp-2026-12-04-v5/README.md).
Запуск и проверка: [актуальная инструкция](docs/api/mvp-current.md), [проектный skill](skills/session-pii-mvp/SKILL.md),
[Docker runtime v2](docs/api/docker-service-v2.md).

| Что | Где |
|---|---|
| Вход в базу знаний | [docs/index.md](docs/index.md) |
| ТЗ разметки | [Правила MVP](docs/data/annotation-guidelines.md) |
| Установка и работа с ТЗ | [Инструкция для команды](docs/data/annotation-workflow.md) |
| Классы и границы сущностей | [Таблица полей и примеров](docs/data/annotation-class-fields.md) |
| Формат аннотации | [JSON-контракт](docs/data/schema.md) |
| Задание для LLM | [Промпт](docs/data/llm-annotation-prompt.md) |
| Правила и коэффициенты | [Общий конфиг](configs/annotation-estimator-policy.json) |
| Синтетические диалоги | [Примеры и разбор разногласий](docs/data/annotation-synthetic-examples.md) |
| Первый проход LLM | [Отчёт и ограничения](docs/experiments/2026-11-18-llm-annotation-pilot.md) |
| Статистика населённых пунктов и домов | [Расчёт средних](docs/experiments/2026-11-18-population-size-means.md) |
| Исследование PII-детекторов и API | [Результат исследования](docs/project/detector-research-summary.md) |
| План и чекпоинты | [docs/project/roadmap.md](docs/project/roadmap.md) |
| Открытые вопросы (к ментору и команде) | [docs/project/open-questions.md](docs/project/open-questions.md) |
| Как мы работаем | [CONTRIBUTING.md](CONTRIBUTING.md) |
| Правила для AI-агентов | [AGENTS.md](AGENTS.md) |
| Презентации и публикация | [deliverables/](deliverables/) |

## Статус
Собран HTTP runtime v2 с regex + GLiNER, адаптером, линкером и механизмом риска. Подготовлен и опубликован синтетический [session-benchmark-2400-v5](https://huggingface.co/datasets/tanellD/session-pii-dataset). Завершён [GigaChat array-v3 на validation/test](docs/experiments/2026-12-03-gigachat-array-v3-full.md), выполнено сравнение с сохранённой Gemma и совместная калибровка весов и порогов на validation. Есть первичные нагрузочные результаты; нагрузка полного сервиса на мощном стенде остаётся следующим этапом.

Прежние отчёты и презентации сохранены как история. Актуальны [презентация v5](deliverables/03-mvp-2026-12-04-v5/README.md), [выбор режима и политики](docs/api/mvp-current.md) и [skill запуска](skills/session-pii-mvp/SKILL.md). Результаты на синтетике и успешных срезах не подтверждают качество на реальном трафике.

## Быстрый старт
Docker Engine и Compose, из корня актуального checkout, Windows PowerShell:

```powershell
$env:PII_HOST_PORT='8020'
$env:PII_DETECTOR_MODE='regex'
$env:PII_LINKER_MODE='bypass'
$env:PII_RISK_POLICY='/app/configs/runtime-risk-policy.json'
docker compose -p pii-mvp up --build -d --wait --wait-timeout 240
Invoke-RestMethod http://127.0.0.1:8020/readyz
python -X utf8 tools/smoke_service.py --base-url http://127.0.0.1:8020 --expect-adapter
```

Swagger: http://127.0.0.1:8020/docs. Python нужен только для smoke. Это проверка API, состояния и regex без внешних API; полнота анализа ожидаемо ограничена. Для GLiNER, Gemma и GigaChat с зафиксированными политиками используйте [актуальную инструкцию](docs/api/mvp-current.md). Политики экспортируются без нового подбора: `python -X utf8 tools/export_mvp_risk_policies.py --check`.

Состояние в памяти одного процесса: используйте одну реплику/worker; перезапуск теряет сессии. На Linux/macOS переменные задаются через `export`.

## Калькулятор и сохранённый пилот разметки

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

## Данные и ключи

В Git хранятся код, конфиги, документация и синтетические регрессионные примеры. Содержимое `data/`, выгрузки, результаты прогонов и `.env` не публикуются. Реальные ПДн запрещены: [ADR-0002](docs/decisions/0002-no-real-pii.md).

Для бесплатной проверки API и сохранённого пилота `.env` не нужен. Для внешних API создайте его из `.env.example`, если файла ещё нет, и заполните нужный ключ только локально. Модельные прогоны уже выполнены и описаны в отчётах; новые обращения запускаются явно. Сборщики VK/ОК и поиск адреса не запускаются при установке или выполнении демо.

Изменения ТЗ, кода и примеров рассматриваются в одном PR; для нового корпуса фиксируются версия инструкции, хеш политики и статус проверки человеком. Публикация ветки не означает выпуск датасета.

## Лицензия
На выбор: [MIT](LICENSE-MIT) или [Apache-2.0](LICENSE-APACHE).

## Сессионный HTTP-сервис

Сборка сервиса находится в src/session_pii. Docker runtime v2 по умолчанию использует regex + адаптер v2 и явный bypass линкера; GLiNER и Gemma включаются отдельно. Запуск: docker compose up --build. [Docker v2: сборка, API, логи и тайминги](docs/api/docker-service-v2.md); [исходный каркас](docs/api/service-scaffold.md).
