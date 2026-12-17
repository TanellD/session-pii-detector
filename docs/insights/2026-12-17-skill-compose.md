# Режим запуска определяется файлом Compose

- Дата — 17 декабря 2026
- Автор — команда session-pii
- Связано с [инструкцией запуска](../../skills/session-pii-mvp/SKILL.md) и [включением профильного линкера](https://github.com/TanellD/session-pii-detector/pull/66)

## Что увидели

В main на коммите 3f45c82 команда быстрого запуска из прежнего скилла выбирала gliner и profile, хотя переменные оболочки задавали regex и bypass. В основном compose.yaml режимы заданы явно. Для запуска без весов нужен compose.runtime.yaml.

## Доказательство

После установки переменных из инструкции в PowerShell сравнить только два поля без вывода ключей.

```powershell
foreach ($file in 'compose.yaml','compose.runtime.yaml') {
    $config = docker compose -f $file config --format json | ConvertFrom-Json
    $config.services.'pii-service'.environment | Select-Object PII_DETECTOR_MODE,PII_LINKER_MODE
}
```

На локальном Docker в отдельных проектах проверены обе ветки. Для regex выполнили сборку и `python tools/smoke_service.py --base-url http://127.0.0.1:18050 --expect-adapter`. Повтор и извлечение прошли, анализ неполный из-за отсутствия NER и обхода линкера. Для профилей использовали существующий образ, том NER и локальные веса. Команда `python tools/smoke_profile.py --url http://127.0.0.1:18049` проверила полное покрытие, одного владельца, тревогу на второй реплике, повтор, изоляцию и сброс.

## Что это значит для проекта

Сохранять выбранные файлы Compose при запуске, диагностике и остановке. Сверять фактический режим по /readyz перед проверкой, поскольку готовность HTTP сама по себе не подтверждает наличие линковки.
