# Доработки после MVP

[Скачать PowerPoint](session-pii-checkpoint.pptx) · [Открыть PDF](session-pii-checkpoint.pdf) · [Черновик для Хабра](../../docs/project/drafts/habr-session-pii.md)

На слайде о ложных тревогах показан весь конвейер с GLiNER 2.5, дообученной головой и профилями (`head_profile`). FP0 измеряет долю уверенно отрицательных сессий с тревогой. Для пилота предлагается режим наблюдения.

## Как проверить данные

Запускать из корня проекта с локальными синтетическими релизами, сохранёнными оценками моделей и окружением эксперимента. Скрипты оценки используют также исходники в `outputs/pr63-gliner25-zero`.

| Что проверяем | Команда |
|---|---|
| Объём и длина старых и новых сессий | `python tools/deck_data_check.py` |
| Графики по длине, ошибки линкеров и прежние 99% Gemma | `python tools/checkpoint_length.py` |
| HTTP через loopback с восемью клиентами | `python tools/stress_http_checkpoint.py --workers 1 --clients 8 --label local` и `python tools/check_http_checkpoint.py` |
| Runpod, 16 vCPU и 32 ГБ, 4 процесса | `python tools/pack_stress_linker_v2.py --http`, распаковать архив на стенде и выполнить `bash start-http.sh`. После выгрузки выполнить `python tools/check_http_checkpoint.py --label runpod32` |
| Пример с двумя владельцами в HTTP API | `python tools/demo_habr_session.py` |
| Отбор на валидации и оценки на полных и общих выборках | `python tools/final_linker_v2.py` |
| Парные интервалы для сравнения с LoRA | `python tools/check_final_linker_v2.py` |
| Ошибки назначения и оценки риска | `python tools/habr_error_cases.py` |
| Подготовка нагрузочного теста | `python tools/pack_stress_linker_v2.py`, затем `bash start-cpu.sh` на стенде |
| Сводные таблицы по сохранённым замерам | `python tools/publish_linker_v2.py` |

[Отчёт с конфигурацией стенда и метриками](../../docs/experiments/2026-12-17-final-linker-v2.md). Проверка работает на синтетических данных без независимого аудита. Калибровка на validation не гарантирует соблюдения порога FP0 на других наборах.

## Окружение эксперимента

Для расчётов нужен код детектора и оценки из [PR 63](https://github.com/TanellD/session-pii-detector/pull/63). Из чистой копии репозитория выполните:

```sh
git fetch origin pull/63/head
git worktree add --detach outputs/pr63-gliner25-zero 197ba73ed2ae3941bdd4e8989d71341d84ba52ce
```

Релизы, предсказания, параметры моделей и журналы хранятся вне Git. Для пересчёта нужны каталоги `data/releases`, `data/experiments`, сохранённые результаты в `outputs/pr63-gliner25-zero/data` и старый снимок теста в `outputs/session-adapter-integration/data/experiments`. Состав входов по шагам указан в скриптах. Демонстрация API использует заглушки и работает без этих файлов с зависимостями сервиса.

Для точного повтора HTTP используйте исходный архив `data/experiments/final-linker-v2/runpod-http.tar.gz` в отдельном окружении. Для повторной упаковки поместите его каталоги `src`, `configs` и `tools` в `data/experiments/final-linker-v2/http-runtime/`. Сборщик пишет отдельный архив с суффиксом `-replay`. Замер относится к экспериментальному снимку сервиса. Включение нового линкера по умолчанию в main в этот чекпоинт не входит.

[Подробности нагрузочного теста](../../docs/experiments/2026-12-17-checkpoint-length-http.md) · [Разбор дальних связей](../../docs/insights/2026-12-17-gemma-gap.md)
