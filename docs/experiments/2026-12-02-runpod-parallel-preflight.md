# Эксперимент: offline-проверка параллельного runner

- Дата / автор: 2026-12-02, команда проекта.
- Issue: продолжение сравнения линкеров из PR53/PR54.
- Гипотеза: независимые сессии можно выполнять одновременно, сохраняя историю.

## Настройка

- Данные: синтетические fixture и `cheap-linker-benchmark-v1-2026-11-26`, test.
- Конфиг: `configs/linker-runpod-gemma31.json`, session-workers=4 в dry-run.
- Коммит: 845138e + незакоммиченные изменения runner и тестов.
- Железо: локальная Windows; без GPU и удалённых запросов.

```powershell
& ../session-adapter-integration/.venv-gliner/Scripts/python.exe -X utf8 -m unittest discover -s tests -p test_runpod_benchmark.py -v
& ../session-adapter-integration/.venv-gliner/Scripts/python.exe -X utf8 -m unittest discover -s tests -p test_linker_benchmark.py -v
& ../session-adapter-integration/.venv-gliner/Scripts/python.exe -X utf8 tools/run_linker_benchmark.py --package ../session-adapter-integration/data/experiments/cheap-linker-benchmark-v1-2026-11-26 --split test --api-config configs/linker-runpod-gemma31.json --deployment-id planned-bf16 --session-workers 4 --run data/experiments/runpod-gemma31-test-c4 --dry-run
```

## Результаты

Каждая группа тестов прошла 5 проверок. Dry-run подтвердил 480 test-сессий,
`api_called=false`. Это не замер производительности моделей.

## Анализ ошибок

Добавлена проверка попадания вызова с невалидным ответом в timing, даже если
успешных сессий нет. История сессий изолирована; кэш API включает session_id.
При resume скорость не публикуется как RPS полного прогона.

## Вывод и следующий шаг

Нужны живой пилот, прогрев и независимые окна нагрузки. Политика для test
замораживается на validation. Платные ресурсы в этой проверке не создавались.
