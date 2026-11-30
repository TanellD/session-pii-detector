"""Оценка пяти линкеров Caila на размеченных спанах session-alerts-v2."""

import argparse
from dataclasses import replace
import fcntl
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from zipfile import BadZipFile, ZipFile


ROOT = Path(__file__).resolve().parents[1]
SERVICE_COMMIT = '55f77227d6e88e23237df364f0d81d41d265840d'
ENDPOINT = 'https://caila.io/api/openai/v1'
MODELS = (
    'google/gemma-4-26b-a4b-it',
    'qwen/qwen3.8-27b',
    'meta/muse-glimmer-30b',
    'openai/gpt-oss-20b',
    'gigachat-3-10b',
)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def load_archive(path, split):
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read('session-alerts-v2/manifest.json'))
        raw = archive.read('session-alerts-v2/sessions.json')
    digest = sha256(raw)
    if manifest['version'] != 'session-alerts-v2' or manifest['sessions_sha256'] != digest:
        raise ValueError('Версия корпуса или хеш sessions.json не совпадает с манифестом')
    docs = json.loads(raw)
    sources = {doc['session_id']: doc for doc in docs}
    splits = {row['session_id']: row['split'] for row in manifest['sessions']}
    if (sources.keys() != splits.keys() or len(sources) != len(docs)
            or len(splits) != len(manifest['sessions'])):
        raise ValueError('ID сессий в корпусе и манифесте не совпадают или повторяются')
    selected = [doc for doc in docs if splits[doc['session_id']] == split]
    if not selected:
        raise ValueError(f'В корпусе отсутствует split {split}')
    return selected, digest


def read_api_key():
    path = ROOT / '.env'
    if path.is_file():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            name, _, value = line.partition('=')
            value = value.strip().strip('\"\'')
            if name.strip() == 'CAILA_API_KEY' and value:
                return value
    raise ValueError('Укажите CAILA_API_KEY в .env в корне репозитория')


def write_json(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def configure_runtime(path):
    if not (path / 'src/session_pii/gemma_linker.py').is_file():
        raise ValueError(f'Не найден runtime {SERVICE_COMMIT[:7]}. См. docs/experiments/caila-linker-validation.md')
    sys.path[:0] = [str(path / 'src'), str(path / 'tools'), str(path)]
    sources = ('src/session_pii/gemma_linker.py', 'src/session_pii/components.py',
               'src/session_pii/models.py', 'tools/ownership.py', 'tools/evaluate_random_linker.py')
    return {source: sha256((path / source).read_bytes()) for source in sources}


def prepare_sessions(docs):
    from session_pii.models import Candidate, Message
    from tools.ownership import owner_ids

    prepared = {}
    for doc in docs:
        messages = {row['id']: (Message(message_id=i, text=row['text']), [])
                    for i, row in enumerate(doc['messages'], 1)}
        if not messages or len(messages) != len(doc['messages']):
            raise ValueError(f'Пустые или повторяющиеся сообщения в {doc["session_id"]}')
        seen = set()
        for row in doc['entities']:
            message, candidates = messages[row['message_id']]
            candidate = Candidate(type=row['type'], start=row['start'], end=row['end'])
            span = (row['message_id'], candidate.type, candidate.start, candidate.end)
            if not candidate.start < candidate.end <= len(message.text) or span in seen:
                raise ValueError(f'Некорректный или повторный спан в {doc["session_id"]}')
            owner_ids(row['person_id'])
            seen.add(span)
            candidates.append((row['id'], candidate))
        if len({row['id'] for row in doc['entities']}) != len(seen):
            raise ValueError(f'Повторяющиеся ID спанов в {doc["session_id"]}')
        prepared[doc['session_id']] = list(messages.values())
    return prepared


def caila_completion(settings, body):
    # curl читает конфиг из stdin. Ключ отсутствует в аргументах процесса.
    config = '\n'.join((
        'url = ' + json.dumps(settings.base_url + '/chat/completions'),
        'header = ' + json.dumps('Authorization: ' + settings.api_key),
        'header = "Content-Type: application/json"',
        'data-binary = ' + json.dumps(json.dumps(body, ensure_ascii=False), ensure_ascii=False),
        'silent',
        f'max-time = {settings.timeout_seconds}',
        'max-filesize = 2097152',
        r'write-out = "\nCAILA_HTTP %{http_code}\n"',
    ))
    try:
        response = subprocess.run(['curl', '--disable', '--config', '-'], input=(config + '\n').encode('utf-8'),
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  timeout=settings.timeout_seconds + 5)
    except subprocess.TimeoutExpired as error:
        raise TimeoutError('Таймаут curl') from error
    if response.returncode == 28:
        raise TimeoutError('Таймаут curl')
    if response.returncode == 63:
        raise ValueError('Ответ Caila слишком велик')
    if response.returncode:
        raise URLError(f'curl завершился с кодом {response.returncode}')
    raw, marker, status_line = response.stdout.rpartition(b'\nCAILA_HTTP ')
    if not marker or not status_line.strip().isdigit():
        raise ValueError('Нет HTTP-статуса от curl')
    status = int(status_line.strip())
    if status != 200:
        raise HTTPError(settings.base_url, status, 'Ошибка Caila', {}, None)
    return json.loads(raw)


def run_session(settings, messages, response_format):
    from session_pii.components import Fact
    from session_pii.gemma_linker import GemmaLinker

    calls, predictions = [], {}

    def complete(body):
        if response_format == 'prompt':
            schema = body.pop('response_format')['json_schema']['schema']
            body['messages'][0]['content'] += '\nJSON Schema: ' + json.dumps(schema)
        start = time.monotonic()
        call = dict(message_index=message.message_id, response_received=False, valid_assignments=False)
        calls.append(call)
        try:
            raw = caila_completion(settings, body)
        finally:
            call['seconds'] = time.monotonic() - start
        call['response_received'] = True
        usage = raw.get('usage') if isinstance(raw, dict) else None
        if isinstance(usage, dict):
            call['usage'] = {name: usage[name] for name in ('prompt_tokens', 'completion_tokens', 'total_tokens')
                             if type(usage.get(name)) is int}
        return raw

    linker = GemmaLinker(settings, complete=complete)
    facts, history = (), ()
    for message, rows in messages:
        candidates = tuple(candidate for _, candidate in rows)
        try:
            result = linker.link_with_context(message, candidates, facts, history)
        except HTTPError as error:
            error.close()
            return dict(status='failed', error=f'HTTP {error.code}', http_status=error.code, calls=calls)
        except (URLError, TimeoutError, OSError) as error:
            return dict(status='failed', error=f'Сеть или TLS ({type(error).__name__})', calls=calls)
        except json.JSONDecodeError:
            # И тело HTTP, и строка content разбираются как JSON.
            calls[-1]['response_received'] = True
            return dict(status='failed', error='Ответ не разбирается как JSON', calls=calls)
        except (ValueError, AttributeError, KeyError, TypeError) as error:
            return dict(status='failed', error=f'Некорректный ответ линкера ({type(error).__name__})', calls=calls)
        if candidates:
            calls[-1]['valid_assignments'] = True
        for (entity_id, candidate), owners, service_contact in zip(rows, result.person_ids, result.service_contacts):
            value = message.text[candidate.start:candidate.end]
            facts += (Fact(candidate.type, value, owners, entity_id, message.message_id, service_contact),)
            predictions[entity_id] = dict(person_id=owners, service_contact=service_contact)
        history += (message,)
    return dict(status='complete', predictions=predictions, calls=calls)


def report(state, docs):
    from evaluate_random_linker import pairwise

    def metrics(results, selected):
        gold = [doc for doc in docs if doc['session_id'] in selected]
        predictions = [[results[doc['session_id']]['predictions'][row['id']] for row in doc['entities']]
                       for doc in gold]
        summary = pairwise(gold, predictions)
        summary['known_mentions_assigned'] = sum(row['person_id'] is not None and pred['person_id'] is not None
                                                for doc, rows in zip(gold, predictions)
                                                for row, pred in zip(doc['entities'], rows))
        summary['unknown_mentions_assigned'] = sum(row['person_id'] is None and pred['person_id'] is not None
                                                  for doc, rows in zip(gold, predictions)
                                                  for row, pred in zip(doc['entities'], rows))
        return summary

    results = state['results']
    completed = {model: {sid for sid, row in rows.items() if row['status'] == 'complete'}
                 for model, rows in results.items()}
    common = set.intersection(*completed.values())
    summary = {}
    for model, rows in results.items():
        calls = [call for row in rows.values() for call in row['calls']]
        received = sum(call['response_received'] for call in calls)
        valid = [call['seconds'] for call in calls if call['valid_assignments']]
        summary[model] = dict(selected=len(docs), completed=len(completed[model]),
                              failed={sid: row['error'] for sid, row in rows.items() if row['status'] == 'failed'},
                              unattempted=len(docs) - len(rows), calls=len(calls), valid_assignments=len(valid),
                              responses_received=received, valid_assignments_rate=len(valid) / received if received else None,
                              median_valid_call_seconds=statistics.median(valid) if valid else None,
                              pairwise_completed=metrics(rows, completed[model]), pairwise_common=metrics(rows, common))
    return dict(identity=state['identity'], common_completed_sessions=sorted(common), models=summary)


def run(args, docs, prepared, identity):
    from session_pii.gemma_linker import GemmaSettings

    output = args.output.resolve()
    if not output.is_relative_to(ROOT / 'data') or output == ROOT / 'data':
        raise ValueError('Каталог прогона должен быть внутри data/')
    output.mkdir(parents=True, exist_ok=True)
    with (output / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state_path = output / 'checkpoint.json'
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding='utf-8'))
            if not args.resume or state['identity'] != identity:
                raise ValueError('Укажите --resume с теми же параметрами либо новый --output')
        else:
            state = dict(identity=identity, results={model: {} for model in args.model})
        settings = GemmaSettings(api_key=read_api_key(), base_url=ENDPOINT, timeout_seconds=args.timeout,
                                 max_tokens=args.max_tokens)
        write_json(state_path, state)
        stop = False
        try:
            for model, results in state['results'].items():
                for sid, messages in prepared.items():
                    if results.get(sid, {}).get('status') == 'complete':
                        continue
                    result = run_session(replace(settings, model=model), messages, args.response_format)
                    results[sid] = result
                    write_json(state_path, state)
                    if result['status'] == 'failed':
                        print(f'Проблема: {model} / {sid} / {result["error"]}', file=sys.stderr, flush=True)
                        status = result.get('http_status')
                        if status in {401, 402, 429} or result['error'].startswith('Сеть или TLS'):
                            stop = True
                            break
                        if status in {403, 404}:
                            break
                    else:
                        print(f'{model} / {sid} / готово', flush=True)
                if stop:
                    break
        finally:
            summary = report(state, docs)
            write_json(output / 'summary.json', summary)
        print(f'Отчёт: {output / "summary.json"}', flush=True)
        return 0 if all(row['completed'] == len(docs) for row in summary['models'].values()) else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--split', choices=('development', 'test'), default='development')
    parser.add_argument('--model', action='append', choices=MODELS, help='Вызовите несколько раз для поднабора моделей')
    parser.add_argument('--limit', type=int, help='Проверить только первые N сессий выбранной части')
    parser.add_argument('--output', type=Path, default=ROOT / 'data/caila-linker-validation-schema')
    parser.add_argument('--runtime', type=Path, default=ROOT / 'data/caila-linker-runtime-55f7722')
    parser.add_argument('--timeout', type=int, default=90)
    parser.add_argument('--max-tokens', type=int, default=4096)
    parser.add_argument('--response-format', choices=('prompt', 'schema'), default='schema')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    args.model = list(dict.fromkeys(args.model or MODELS))
    args.runtime = args.runtime.resolve()
    if (args.limit is not None and args.limit < 1) or min(args.timeout, args.max_tokens) < 1:
        parser.error('--limit, --timeout и --max-tokens должны быть положительными')
    try:
        docs, digest = load_archive(args.archive, args.split)
        docs = docs[:args.limit]
        runtime = configure_runtime(args.runtime)
        prepared = prepare_sessions(docs)
        identity = dict(dataset='session-alerts-v2', sessions_sha256=digest, split=args.split,
                        ids=list(prepared), service_reference=SERVICE_COMMIT, runtime_sha256=runtime,
                        script_sha256=sha256(Path(__file__).read_bytes()), endpoint=ENDPOINT, models=args.model,
                        transport='curl', authorization='raw',
                        context_messages=3, temperature=0, max_tokens=args.max_tokens, timeout=args.timeout,
                        response_format=args.response_format)
        if args.dry_run:
            per_model = sum(bool(rows) for messages in prepared.values() for _, rows in messages)
            print(json.dumps(dict(split=args.split, sessions=len(docs), models=args.model,
                                  requests_per_model=per_model, requests_total=per_model * len(args.model)),
                             ensure_ascii=False, indent=2))
            return 0
        return run(args, docs, prepared, identity)
    except (BadZipFile, ValueError, KeyError, OSError, ImportError) as error:
        parser.exit(2, f'Проблема подготовки: {error}\n')


if __name__ == '__main__':
    sys.exit(main())
