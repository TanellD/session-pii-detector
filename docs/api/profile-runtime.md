# Локальная линковка для пилота

В Compose по умолчанию работают NER с регулярными выражениями, адаптер v2 и GLiNER 2.5 с дообученной головой и профилями. Конфигурация `head_profile` не использует LoRA или ключи внешних API. Решение возвращается вызывающему приложению. Рекомендуемый режим пилота — наблюдение без автоматической блокировки.

## Что нужно кроме Git

- Подготовленный NER в Docker-томе `pii-docker-service-v2-gliner-model` с путём backbone `/models/gliner/backbone`. Для подготовки см. [инструкцию по NER](docker-service-v2.md#gliner-в-контейнере). В ней достаточно выполнить шаги до заполнения тома. Образ помощника собирается через `docker build --target runtime -t session-pii:service-v2-runtime .`. Другой том задайте через `PII_MODEL_VOLUME`.
- Локальная копия [fastino/gliner2.5-multi-v1](https://huggingface.co/fastino/gliner2.5-multi-v1) в `data/experiments/gliner25-ownership-2026-12-14/model`. Нужны файлы из раздела `base` в [списке SHA-256](../../configs/profile-checksums.json).
- Комплект команды `data/experiments/final-linker-v2/bundle` из [эксперимента](../experiments/2026-12-17-final-linker-v2.md). В него входят `head.pt`, `profile.json`, `linker.json`, `risk.json`. Без них чистый клон не воспроизводит модель. Берите проверенный комплект целиком. Не заменяйте его базовой моделью или файлами LoRA.

Хеши проверяются при старте. Загрузка модели идёт локально, каталогам достаточно прав чтения. Для другого расположения весов передайте абсолютные пути на хосте. Вместо копирования весов в чистый клон можно указать путь к исходному рабочему каталогу с экспериментами.

```powershell
$env:PII_GLINER25_HOST = (Resolve-Path data/experiments/gliner25-ownership-2026-12-14/model).Path
$env:PII_BUNDLE_HOST = (Resolve-Path data/experiments/final-linker-v2/bundle).Path
docker compose up --build -d --wait --wait-timeout 600
python -X utf8 tools/smoke_profile.py
python -X utf8 tools/smoke_profile.py --example
docker compose down
```

Для нестандартного порта задайте `PII_HOST_PORT` и передайте `--url http://127.0.0.1:ПОРТ` скрипту проверки. При наличии локального образа с совместимыми CPU-зависимостями можно вместо полной сборки выполнить `docker compose build --build-arg PROFILE_BASE=session-pii:service-v2-gliner`, затем `docker compose up -d --no-build --wait --wait-timeout 600`. Не используйте непроверенные образы.

## Поведение API

До готовности обоих компонентов клиент должен дождаться HTTP 200 от `/readyz` и проверить `mode=gliner`, `linker_mode=profile`, `policy_version=joint-owner-v1`. Порог связи и веса риска поставляются вместе. Для запуска через Uvicorn задайте переменные контейнера из Dockerfile, включая `PII_MODEL_DIR`, `PII_PROFILE_BUNDLE` и `PII_GLINER25_DIR`. Режим profile требует `PII_LINKER_FALLBACK=error` и пустой `PII_RISK_POLICY`. При ошибке линковки клиент получает HTTP 502 и может повторить запрос с той же версией состояния.

Модель общая для процесса. Сессия хранит историю назначений и фрагменты контекста в памяти. Значения контактов в цитатах заменяются типами, но в истории могут остаться имена и окружающий текст. Состояние обновляется только после успешной обработки, сбрасывается вместе с сессией и теряется при перезапуске. Используйте один worker или закрепляйте все запросы одной сессии за одним процессом. Применяются текущие правила сервиса, включая [однократный учёт PERSON](../experiments/2026-12-10-person-slot-scoring.md). Оценки из эксперимента нельзя автоматически переносить на эту сборку.

## Без весов

Для проверки API и regex используйте `docker compose -f compose.runtime.yaml up --build -d --wait`, затем `python tools/smoke_service.py --expect-adapter` и `docker compose -f compose.runtime.yaml down`. Этот режим явно помечает анализ как неполный. Настройка других линкеров описана в [инструкции MVP](mvp-current.md).
