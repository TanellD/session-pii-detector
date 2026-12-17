# Датасет на Hugging Face

[Публичный выпуск](https://huggingface.co/datasets/tanellD/session-pii-dataset/tree/3c2bc6121bf78d84bd1582b27732bd21f3a858d4) под лицензией CC BY 4.0. Для новых экспериментов указывайте конфигурацию явно.

```python
from datasets import load_dataset

repo = "tanellD/session-pii-dataset"
revision = "3c2bc6121bf78d84bd1582b27732bd21f3a858d4"
main = load_dataset(repo, "diverse_v2", revision=revision, token=False)
long_test = load_dataset(repo, "workshops_v2", split="test", revision=revision, token=False)
print(main.num_rows, len(long_test))
```

Команда выше возвращает 2160 обучающих, 720 валидационных и 720 тестовых сессий Diverse v2. Отдельно доступны 192 длинные сессии Workshops v2. Параметры выбирайте на validation. На Workshops проверяйте перенос без повторной настройки. Free200 в публичный выпуск не входит. Все диалоги синтетические, разработчики видели тестовые примеры, независимое ревью не завершено.

Вход сервиса — доступный префикс `messages`. Владельцы в `entities[].owner_ids`, целевой момент `expected_first_alert` и другие метки предназначены для оценки. Для обратной совместимости без имени конфигурации загружается прежняя `sessions`. Доступны [проверка загрузки и пояснение форматов](../insights/2026-12-17-hf-jsonl.md).

## Подготовка файлов v2 без публикации

В окружении из `tools/requirements-hf.lock.txt` запустите `python -X utf8 tools/prepare_hf_diverse_v2.py`. Скрипт читает локальные каталоги `session-diverse-3600-v2`, `session-workshops-192-v2` и README из `session-benchmark-2400-v5-hf-corrected` под `data/releases`. Базовый путь можно изменить через `--releases`. Результат в `data/releases/hf-diverse-v2-publish` можно перенести через `--output`. Проверяются манифесты, согласованность разметки и равенство JSONL и Parquet. Команда не отправляет файлы в Hub.

## Архивная инструкция для session-benchmark-2400-v5

Ниже сохранён порядок подготовки и повторной сборки. Имена `draft`, `final` и `corrected` обозначают локальные этапы выпуска, а не разные актуальные публичные датасеты. Независимое человеческое ревью не завершено; публикация не означает его прохождения.

## Происхождение и локальные пакеты

Исходный пакет — замороженный `session-benchmark-2400-v5`, не объединение старых
корпусов. Подготовка не запускает модели и не меняет данные или разметку.
Карточка — [dataset-card.md](dataset-card.md); числа подставляются из gold.
Исходный набор сейчас находится в отдельном worktree:
`outputs/session-adapter-integration/data/experiments/session-benchmark-2400-v5-2026-11-26`.
Этот путь локальный: после переноса замените его фактическим каталогом v5.

## Подготовленный черновик

`data/releases/session-benchmark-2400-v5-hf-draft-final` — локальный пакет вне Git.
В нём README для HF, исходные выгрузки, отдельные конфигурации sessions/ner/ownership,
метаданные и документация. Пользователь выбрал CC BY 4.0 и адрес `tanellD/session-pii-dataset`. Финальный пакет — `data/releases/session-benchmark-2400-v5-hf-corrected`; репозиторий HF создан, загружен и открыт публично 01.12.2026.
При новой загрузке нужно проверить состав нового пакета; текущий выпуск уже опубликован.
Нет автоматически поставленной подписи человека об отсутствии реальных ПДн.

## Сборка

Из корня проекта, Python с поддержкой `Path.is_relative_to`:

```powershell
python -m venv .venv-hf
& ./.venv-hf/Scripts/python.exe -m pip install -r tools/requirements-hf.lock.txt
python -X utf8 tools/prepare_hf_dataset.py prepare --source outputs/session-adapter-integration/data/experiments/session-benchmark-2400-v5-2026-11-26 --output data/releases/session-benchmark-2400-v5-hf-draft-final
python -X utf8 tools/prepare_hf_dataset.py verify --release data/releases/session-benchmark-2400-v5-hf-draft-final
& ./.venv-hf/Scripts/python.exe -X utf8 tools/check_hf_dataset.py --release data/releases/session-benchmark-2400-v5-hf-draft-final
python -X utf8 -m unittest discover -s tests -p test_hf_release.py
```

Существующий output не перезаписывается: для повторной сборки используйте новый
каталог. Сборщик сначала проверяет исторические SHA256 исходного набора.
`requirements-hf.lock.txt` фиксирует проверенное окружение Windows / Python 3.11;
`requirements-hf.txt` задаёт диапазоны прямых зависимостей для других окружений.
Проверка HF загружает каждую конфигурацию через JSON builder `datasets`, проверяет
метаданные карточки и сравнивает все строки с экспортом; сетевой доступ к HF
для этой проверки не требуется. Холодная установка библиотек требует интернета.

Сборщик использует явный список файлов. Нет рекурсивной загрузки исходного
worktree, каталога data или API-кэша. Преобразование владельцев в `owners: list`
сделано только в дополнительной конфигурации; исходный gold сохранён без изменений.
Списки case_flags и исходная служебность доступны через original/, не следует
восстанавливать их по пустому списку owners.

## Лицензия и проверка выпуска

Пользователь выбрал `cc-by-4.0` (CC BY 4.0). Сборщик также поддерживает `cc-by-4.0`
и `cc0-1.0`; окончательный вариант задаётся при новой сборке:

```powershell
python -X utf8 tools/prepare_hf_dataset.py prepare --source outputs/session-adapter-integration/data/experiments/session-benchmark-2400-v5-2026-11-26 --output data/releases/session-benchmark-2400-v5-hf-corrected --license cc-by-4.0 --repo-id tanellD/session-pii-dataset
```

Команда выше собирает выпуск с выбранными пользователем лицензией и адресом.
Проверьте права на публикуемые авторские материалы и вспомогательные документы.
При необходимости другой лицензии сначала обновите сборщик и карточку.
После выбора карточка содержит идентификатор лицензии HF. Официальные условия:
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/),
[CC0](https://creativecommons.org/publicdomain/zero/1.0/).

Перед загрузкой ответственный участник просматривает финальный README,
release-summary.json, состав пакета и синтетические примеры. Проверяются
происхождение, отсутствие реальных профилей и секретов, условия использования
данных и корректность ограничений. Узкий поиск токенов в verify не является
универсальным детектором секретов или реальных ПДн. Не добавляйте в пакет .env,
API-логи, исходники сторонних корпусов или веса моделей. После любых правок
карточки пересоберите пакет, чтобы контрольные суммы оставались корректными.

## План загрузки и загрузка

В корневом `.env` хранится `HF_TOKEN` с правами записи в выбранный dataset repo.
Токен не передаётся аргументом командной строки, не включается в пакет и не
печатается. Никому не отправляйте токен в сообщениях. Адрес `tanellD/session-pii-dataset`
ниже уже указан по выбору пользователя. Сначала выполнить план без сети:

```powershell
python -X utf8 tools/upload_hf_dataset.py --release data/releases/session-benchmark-2400-v5-hf-corrected --repo-id tanellD/session-pii-dataset
```

После проверки выполнить загрузку:

```powershell
& ./.venv-hf/Scripts/python.exe -X utf8 tools/upload_hf_dataset.py --release data/releases/session-benchmark-2400-v5-hf-corrected --repo-id tanellD/session-pii-dataset --env-file .env --tag v0.1 --upload
```

Скрипт создаёт **новый приватный** dataset repo, загружает только проверенную
папку и ставит тег на SHA загруженного коммита. Существующий repo не изменяется.
При обрыве после создания репозитория автоматического повтора поверх него нет:
сначала проверьте состояние на HF; не удаляйте чужие файлы для повторного запуска.
Публичность скрипт не меняет. После проверки Viewer и лицензии можно открыть
доступ в Settings репозитория HF. Этот шаг публикует данные для всех и выполняется
отдельно. До изменения публичности ссылка доступна только авторизованным участникам.

## Проверка после загрузки

Загруженный выпуск: [tanellD/session-pii-dataset](https://huggingface.co/datasets/tanellD/session-pii-dataset),
публичный, тег `v0.1`, коммит `68fca0ee017b43810f7fe1738c7455c926bc1c8e`.
Для повторной проверки состава, всех хешей и чтения конфигураций:

```powershell
& ./.venv-hf/Scripts/python.exe -X utf8 tools/verify_hf_dataset_remote.py --release data/releases/session-benchmark-2400-v5-hf-corrected --repo-id tanellD/session-pii-dataset --revision v0.1 --env-file .env --output outputs/huggingface-release-2026-12-01/remote-verification.json
```

При прерванной загрузке можно использовать `--resume` у upload_hf_dataset.py:
режим требует приватный repo и отсутствие файлов вне состава пакета. Перед
повтором проверить состояние коммита и тега; завершённый выпуск повторно загружать
не требуется. При уже созданном теге используйте инструмент проверки выше.

Проверить карточку и Viewer для каждой конфигурации и части. Пример загрузки
с использованием токена, уже загруженного из `.env` в окружение Python:

```python
from dotenv import load_dotenv
from datasets import load_dataset

load_dotenv('.env')
for config in ('sessions', 'ner', 'ownership'):
    dataset = load_dataset('tanellD/session-pii-dataset', config, revision='v0.1', token=True)
    print(config, {split: len(rows) for split, rows in dataset.items()})
```

Сопоставить состав с release-summary.json. В итогах экспериментов указывать
адрес HF, тег и SHA коммита. Сохранить все имеющиеся разбиения, не переобучаться
по опубликованному test с представлением результата как независимого.

## Источники формата и API

- [Карточка HF](https://huggingface.co/docs/hub/en/datasets-cards).
- [Конфигурации и разбиения](https://huggingface.co/docs/datasets/repository_structure).
- [Загрузка файлов](https://huggingface.co/docs/huggingface_hub/en/guides/upload).
- [HfApi](https://huggingface.co/docs/huggingface_hub/en/package_reference/hf_api).

Данные остаются вне Git; инструменты и документация должны войти в один PR.
