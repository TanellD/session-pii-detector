# Маршрут Caila влияет на доступность моделей каталога

- Дата — 2026-11-30.
- Автор — @vladimirtimosenko.
- Связано с [валидацией линкеров Caila](../experiments/2026-12-01-caila-linker-validation.md).

## Что увидели

POST через `curl` на `/api/adapters/openai/chat/completions` с ключом непосредственно в заголовке `Authorization` вернул HTTP 200 и ответ `OK` от `gpt-5.5`. Контрольный запрос без ключа вернул HTTP 401 с кодом `mlp.gateway.access_key_required`. Это подтвердило доступ к API и работоспособность ключа для этой модели.

## Доказательство

Запуск линкеров через тот же адаптер вернул HTTP 404 для Gemma, Qwen, Muse и GPT-OSS, HTTP 400 `mlp.open.ai.proxy.unknown_model_by_proxy` для GigaChat. На общем маршруте `/api/openai/v1/chat/completions` с тем же ключом все модели прошли короткий запрос `Reply OK`. Список моделей по этому ключу также включал все проверенные идентификаторы. [Общий маршрут Caila](https://docs.caila.io/blog/2026/09/08/).

Для воспроизведения проверки адаптера из корня репозитория `CAILA_API_KEY` читается из `.env`, а конфиг передаётся `curl` по stdin:

```sh
python3 - <<'PY'
from pathlib import Path
import json
import subprocess

key = next(line.partition('=')[2].strip().strip('"\'') for line in
           Path('.env').read_text(encoding='utf-8-sig').splitlines()
           if line.partition('=')[0].strip() == 'CAILA_API_KEY')
body = {'model': 'gpt-5.5', 'messages': [{'role': 'user', 'content': 'Reply OK'}]}
config = [
    'url = "https://caila.io/api/adapters/openai/chat/completions"',
    'header = ' + json.dumps('Authorization: ' + key),
    'header = "Content-Type: application/json"',
    'data-binary = ' + json.dumps(json.dumps(body)),
    'silent', 'max-time = 30', r'write-out = "\nHTTP %{http_code}\n"',
]
result = subprocess.run(['curl', '--config', '-'], input='\n'.join(config) + '\n',
                        capture_output=True, text=True, check=True)
print(result.stdout.replace(key, '[REDACTED]'))
PY
```

## Что это значит для проекта

Скрипт валидации использует общий маршрут Caila и передаёт `Authorization` без префикса. В отчёте сохраняются маршрут и способ передачи ключа. Диагностические запуски с прежним маршрутом хранятся отдельно.
