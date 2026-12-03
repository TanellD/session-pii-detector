# Проверка подготовки Runpod без обращения к моделям

- Дата / автор: 2026-12-02, команда проекта.
- Запрос: проверить контракт и подготовить запуск Gemma 31B и GigaChat из PR53.
- Гипотеза: штатные prompt, JSON schema и Pipeline можно использовать с vLLM
  через OpenAI-compatible HTTP, сохраняя общий NER и протокол оценки.

## Настройка

- Данные: `cheap-linker-benchmark-v1`, синтетический `session-benchmark-2400-v5`,
  validation; manifest SHA256 `f7d0ad2d07d9d3e68477c31877c389e549b63982f8e3fdc2057a8729ec9179f6`.
- Код: рабочие изменения tools/run_linker_benchmark.py и конфигов поверх worktree
  PR54@`845138e`; точные хеши runtime и runner выводятся dry-run.
- Среда: Windows, Python из соседнего session-adapter-integration/.venv-gliner.
- Никакой аренды GPU, загрузки весов, сетевого инференса или платных вызовов.
- Конфиги: `linker-runpod-gemma31.json`, `linker-runpod-gigachat3.json`.

## Команды

Из корня worktree `outputs/pr54-common-linker-results`:

```powershell
$py='../session-adapter-integration/.venv-gliner/Scripts/python.exe'
& $py -X utf8 -m unittest discover -s tests -p test_runpod_benchmark.py -v
& $py -X utf8 -m unittest discover -s tests -p test_linker_benchmark.py -v
& $py -X utf8 tools/run_linker_benchmark.py --package ../session-adapter-integration/data/experiments/cheap-linker-benchmark-v1-2026-11-26 --api-config configs/linker-runpod-gemma31.json --deployment-id dry-run-bf16 --limit 30 --run data/experiments/runpod-gemma31-pilot --dry-run
& $py -X utf8 tools/run_linker_benchmark.py --package ../session-adapter-integration/data/experiments/cheap-linker-benchmark-v1-2026-11-26 --api-config configs/linker-runpod-gigachat3.json --deployment-id dry-run-bf16 --limit 30 --run data/experiments/runpod-gigachat3-pilot --dry-run
```

## Результаты

Команды выше воспроизводят: три новых offline-теста и пять прежних тестов
benchmark прошли. Оба dry-run выбрали по 30 одинаковых сессий, проверили хеши
пакета и вернули `api_called=false`; каталог результатов не создавался.

Новые проверки покрывают отсутствие вызовов/ключа в dry-run, доставку штатной
JSON schema и выбранного model, отсутствие gold во внешнем запросе, использование
собственного предыдущего владельца, пропуск успешного результата при resume,
запрет resume после смены deployment-id и чтение только выбранного секрета из .env.

## Анализ ограничений

Имитация endpoint не проверяет загрузку моделей, поддержку их архитектур или
chat templates конкретной версией vLLM, GPU-память, structured decoding,
сетевую доступность, качество и latency. Их нужно проверить реальным пилотом
после аренды Pod. До этого удалённый запуск не считается испытанным.
Конфиги задают равные лимиты двух новых прогонов; это не точная сборка Caila
и не неизменённая историческая конфигурация Gemma.

## Вывод и следующий шаг

Локальная подготовка готова: [runbook](../api/runpod-linker-experiment.md)
содержит контракт, команды сервера, SSH-туннель, пилот и полный validation.
После пилота зафиксировать окружение, выполнить парный validation при общей
политике и отдельно подготовить калибровку перед финальным test.
