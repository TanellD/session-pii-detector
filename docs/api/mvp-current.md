# Режимы совместимости MVP

> По умолчанию в рабочей ветке запускается [GLiNER 2.5 с профилями](profile-runtime.md). Ниже описан отдельный режим совместимости MVP. Для тега `v0.1.0-mvp` используйте его исходный `compose.yaml`.

Исходный срез на 03.12.2026. На этой странице собраны инструкции для runtime v2 из релиза MVP. Старые отчёты описывают свои версии экспериментов; их конфиги не являются настройками нового запуска по умолчанию.

## Что уже выполнено

- Сессионный HTTP API, regex + GLiNER, адаптер v2, память процесса, линкер и оценка риска.
- Синтетический `session-benchmark-2400-v5` опубликован как [tanellD/session-pii-dataset](https://huggingface.co/datasets/tanellD/session-pii-dataset).
- [Финальный GigaChat array-v3](../experiments/2026-12-03-gigachat-array-v3-full.md) прошёл validation/test и сравнен с сохранёнными ответами Gemma. Повторного прогона Gemma не было.
- [Финальная презентация](../../deliverables/03-mvp-2026-12-04-v5/README.md) содержит текущие выводы. [Skill](../../skills/session-pii-mvp/SKILL.md) помогает запускать и проверять сервис.

Сервис анализирует `role=user` в русском текстовом чате. Реальные ПДн запрещены. Состояние в памяти: одна реплика и один worker. Маскирование, мультимедиа и агентные форматы вне MVP.

## Быстрая локальная проверка

PR #55 включён в `main`. Для воспроизводимого MVP используйте релизный тег `v0.1.0-mvp`; для дальнейшей разработки — актуальный `main`. Наличие страницы в локальной копии старого каркаса не обновляет код: сверьте commit и возможности по skill.

Из корня актуального checkout при работающем Docker Engine:

```powershell
$env:PII_HOST_PORT='8020'
$env:PII_DETECTOR_MODE='regex'
$env:PII_LINKER_MODE='bypass'
$env:PII_RISK_POLICY='/app/configs/runtime-risk-policy.json'
docker compose -p pii-mvp -f compose.runtime.yaml up --build -d --wait --wait-timeout 240
Invoke-RestMethod http://127.0.0.1:8020/readyz
python -X utf8 tools/smoke_service.py --base-url http://127.0.0.1:8020 --expect-adapter
```

Swagger: http://127.0.0.1:8020/docs. Этот режим проверяет API, regex, состояние и retry; в нём нет полного NER и настоящего линкера, `coverage_complete=false` ожидаем. Он не воспроизводит качество модельных прогонов.

Без Docker установите `requirements-service-test.txt` в отдельное окружение и запустите Uvicorn по [инструкции runtime v2](docker-service-v2.md). Тесты: `python -X utf8 -m unittest discover -s tests/service -v`.

## Какие политики актуальны

| Конфиг | Назначение | Персона / неизвестные |
|---|---|---|
| `configs/runtime-risk-policy.json` | Стандартный baseline, выбран по умолчанию | 0.50 / 0.50 |
| `configs/runtime-risk-gemma-validation-joint.json` | Зафиксированная совместная настройка Gemma | 0.85 / 1.20 |
| `configs/runtime-risk-gigachat-validation-joint.json` | Зафиксированная совместная настройка GigaChat array-v3 | 0.95 / 0.90 |
| `configs/runtime-risk-tuned-validation.json` | Исторический предварительный кандидат | 0.35 / 0.60 |

Числа и полные веса воспроизводятся: `python -X utf8 tools/export_mvp_risk_policies.py --check` и `python -X utf8 tools/build_mvp_v5_presentation.py --print-evidence`. Новые конфиги экспортированы из замороженных validation-политик в `sources.json`, а не подобраны заново. Источник и SHA-256: `configs/mvp-risk-provenance.json`.

Политики содержат одновременно веса классов и пороги. Не переносите политику одной модели на другую и не считайте риск вероятностью. Стандартный runtime автоматически не заменяется экспериментальным. После смены политики нужен новый процесс и новые сессии.

## GLiNER + Gemma

Подготовьте GLiNER и заполните внешний volume по [порядку runtime v2](docker-service-v2.md#gliner-в-контейнере). Веса и manifest сохраняются вне git. Для прежнего Gemma-провайдера нужен `RADEON_API_KEY` в `.env`; актуальную доступность API необходимо проверить перед новым платным запуском.

```powershell
$env:PII_LINKER_MODE='gemma'
$env:PII_RISK_POLICY='/app/configs/runtime-risk-gemma-validation-joint.json'
docker compose -p pii-mvp -f compose.runtime.yaml -f compose.gliner.yaml up --build -d --wait --wait-timeout 240
```

Конфиг `configs/linker-gemma-baseline.json` сохраняет модель, старый контракт, prompt и контекст исторической интеграции. Это выбор исследованной конфигурации; прежние метрики не гарантируют результат нового инференса.

## GLiNER + GigaChat array-v3

Эксперимент завершён, использованные Pod удалены. Адреса в `configs/linker-runpod-*.json` сохранены для происхождения запусков, они не являются рабочими endpoint. Новый запуск требует предоставленного доступного сервера с OpenAI-совместимым Chat Completions и поддержкой строгой схемы.

Скопируйте `configs/linker-gigachat-array-v3.example.json` в игнорируемый `data/local/linker-gigachat.json`; укажите фактический `base_url`, доступный из контейнера. Для удалённого сервера используйте HTTPS. Адрес localhost в шаблоне подходит только Python-клиенту на той же машине с SSH-туннелем; внутри контейнера это сам контейнер. Ключ хранится в `.env` как `RUNPOD_LLM_API_KEY`, не в JSON.

```powershell
$env:PII_LINKER_CONFIG_HOST=(Resolve-Path data/local/linker-gigachat.json).Path
$env:PII_RISK_POLICY='/app/configs/runtime-risk-gigachat-validation-joint.json'
docker compose -p pii-mvp -f compose.runtime.yaml -f compose.gliner.yaml -f compose.linker.yaml up --build -d --wait --wait-timeout 240
```

Overlay `compose.linker.yaml` подключает выбранный JSON read-only и передаёт ключ через переменную окружения с именем из конфига. `PII_LINKER_MODE=gemma` здесь является историческим именем общего OpenAI-совместимого адаптера; фактическая модель и `assignment_schema=array-v3` берутся из JSON. Проверьте readiness и один согласованный smoke перед потоком запросов. Ключ и настройка режима в терминале могут переопределять `.env`; не печатайте развёрнутый `docker compose config` с ключами.

Для Python без контейнера выберите `PII_LINKER_CONFIG` как путь к локальному JSON и `PII_RISK_POLICY` как путь к нужной политике в checkout. Shell должен передать API-ключ из локального `.env` или секретного окружения; сам Uvicorn не загружает `.env` автоматически.

Качество презентации оценивалось на сохранённом NER и общем успешном test-срезе; живое извлечение может отличаться. Полный сервис с новой моделью и новая нагрузка требуют отдельного измерения. Никакие GPU-ресурсы и вызовы API не создаются этой инструкцией автоматически.

## История и проверяемые результаты

- [Контракт и история Runpod](runpod-linker-experiment.md): завершённые этапы и подготовка нового подключения.
- [Проверка объединённой сборки](../experiments/2026-12-03-final-mvp-integration.md): тесты, smoke и ограничения проверки.
- [Разбор метрик презентации](../experiments/2026-12-03-mvp-metric-slices.md): диагностический NER-срез и воспроизведение алертов.
- [Публикация HF](../data/huggingface-release.md): финальный выпуск и архив подготовки.

При остановке своего экземпляра повторяйте все использованные overlay и имя проекта. Не удаляйте модельный volume; завершение контейнера теряет сессионное состояние.
