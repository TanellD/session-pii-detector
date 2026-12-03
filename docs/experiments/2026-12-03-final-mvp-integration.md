# Проверка объединённой сборки MVP

- Дата / автор: 2026-12-03 / команда проекта.
- Связано: PR #52, #53, финальная презентация и skill запуска.
- Цель: проверить совместимость двух открытых PR и текущих локальных дополнений без модельных запросов и платных ресурсов.

## Настройка

- База: main `1974e02`; локально объединены PR #52 `7ee0a9f` и PR #53 `f395d16`.
- Дополнения: ветка `feat/final-mvp-release`, текущий коммит этого изменения.
- Режим живой проверки: `PII_DETECTOR_MODE=regex`, `PII_ADAPTER_REVISION=v2`, `PII_LINKER_MODE=bypass`; штатная политика `configs/runtime-risk-policy.json`.
- Данные: синтетические fixtures тестов. Для полного набора разметки локально подключены существующие агрегированные справочники `rosstat-occupations-2023.json`, `annotation-geography-vpn2020.json`, `housing-occupancy-vpn2020.json` в игнорируемом `data/reference/`. Исходные сессии и справочники не добавляются в git.
- Окружение: Windows, Python 3.11, существующее окружение разработки с зависимостями сервиса, NumPy и jsonschema. CI использует зависимости репозитория и Python 3.12.

## Проверки и воспроизведение

| Проверка | Команда из корня checkout | Результат |
|---|---|---|
| Сервис | `python -X utf8 -m unittest discover -s tests/service -v` | 95 тестов, OK |
| Исследовательские инструменты и fixtures | `python -X utf8 -m unittest discover -s tests -v` | 309 тестов, OK; 3 skipped |
| Хуки проекта | `pre-commit run --all-files` | Все прошли, включая gitleaks |
| Финальная презентация | `python -X utf8 tools/build_mvp_v5_presentation.py --deps ../presentation-deps` | 12 страниц PDF и слайдов PPTX, заметки, границы текста и контраст проверены |
| Skill | `python -X utf8 <путь-к-skill-creator>/scripts/quick_validate.py skills/session-pii-mvp` | Skill is valid |

Путь `--deps` в таблице соответствует локальному worktree; в обычном checkout установите `tools/requirements-presentation.txt` и выберите каталог зависимостей, доступный Python. Рендер текущей версии использует Segoe UI на Windows.

Живой HTTP-процесс запускался временно на localhost и был остановлен после проверки. Повторить в двух терминалах:

```powershell
$env:PII_DETECTOR_MODE='regex'
$env:PII_ADAPTER_REVISION='v2'
$env:PII_LINKER_MODE='bypass'
python -m uvicorn session_pii.app:app --app-dir src --host 127.0.0.1 --port 8137 --workers 1 --no-access-log
```

```powershell
python -X utf8 tools/smoke_service.py --base-url http://127.0.0.1:8137 --expect-adapter
```

Итог smoke: `status=ok`, `exact_retry=true`, `extraction_checked=true`. Полнота ожидаемо `false`: `ner_not_configured`, `linker_bypassed_benchmark`. Полный GLiNER/LLM-путь и новая нагрузка в этой интеграции не запускались.

## Ограничения и вывод

Первый расширенный запуск не прошёл из-за отсутствующих в новом worktree локальных справочников; после их подключения вне git набор прошёл. Docker daemon на локальном стенде недоступен: контейнерный smoke должен пройти отдельной проверкой CI. API-проверка через Uvicorn не заменяет проверку сборки образа.

Защита main требует независимый approval. Локальная интеграция и зелёные проверки не заменяют обязательное review, поэтому результат публикуется как общий PR для его получения.
