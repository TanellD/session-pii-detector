# Запуск MVP зависит от возможностей выбранного checkout

- Дата: 2026-12-03.
- Автор: команда проекта.
- Связано: [skill запуска MVP](../../skills/session-pii-mvp/SKILL.md).

## Что увидели

В основном рабочем каталоге сохранён каркас с `/healthz` и заглушками, а в worktree презентации доступен runtime v2 с `/readyz`, GLiNER overlay и режимами линкера. Переменная `PII_LINKER_MODE` сама по себе не добавляет поддержку линкера старому коду. Текущая страница `service-scaffold.md` в старом checkout не описывает весь модельный запуск.

## Доказательство

Из корня выбранного checkout:

```powershell
git rev-parse HEAD
rg -n 'readyz|PII_DETECTOR_MODE|PII_LINKER_MODE' src/session_pii compose.yaml
python tools/smoke_service.py --help
```

В runtime v2 см. `docs/api/docker-service-v2.md`, `compose.gliner.yaml`, `src/session_pii/app.py`. Наличие `--expect-adapter` также зависит от версии smoke-скрипта.

## Что это значит для проекта

Помощник запуска сначала определяет checkout и доступные компоненты. Успешный API smoke каркаса не обозначает готовность NER или линкера. Для модели выбирается подходящий checkout без замены несохранённых изменений; фактический режим и полнота фиксируются в результате.
