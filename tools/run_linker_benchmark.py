"""Последовательная оценка JSON-линкера или Chat Completions API на сохранённом NER."""
# ruff: noqa: E402
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import statistics
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'src'), str(ROOT/'tools'), str(ROOT)]
from session_pii.components import DetectionResult, EmptyDetector
from session_pii.gemma_linker import ChatCompletion, GemmaLinker, GemmaSettings, PROMPT
from session_pii.models import Message, Span, Verdict
from session_pii.pipeline import Pipeline
from session_pii.risk import RiskEvaluator, RiskPolicy
from calibrate_cached_risk import measured
from evaluate_gemma_linker import matched_linker_metrics
from evaluate_random_linker import extraction


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def api_settings(path, env_file=None, dry_run=False):
    config = read(path)
    config.pop('version')
    key_name = config.pop('api_key_env')
    if not dry_run and not os.environ.get(key_name) and env_file and env_file.exists():
        for line in env_file.read_text(encoding='utf-8-sig').splitlines():
            if line.lstrip().startswith('#') or '=' not in line:
                continue
            name, value = line.split('=', 1)
            if name.strip() == key_name:
                os.environ[key_name] = value.strip().strip('"').strip("'")
    key = 'offline-dry-run' if dry_run else os.environ.get(key_name, '')
    return GemmaSettings(api_key=key, **config)


def write(path, value):
    """Уникальный tmp и ограниченные повторы при блокировке файла Windows/IDE."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    for attempt in range(8):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(.05*(attempt+1))


class FrozenDetector:
    def __init__(self, row):
        self.messages = row['messages']

    def detect(self, message):
        row = self.messages[message.message_id-1]
        if message.text != row['text']:
            raise ValueError('Frozen NER text mismatch')
        return DetectionResult(tuple(Span.model_validate_json(json.dumps({k: v for k, v in s.items() if k != 'value'}))
                                     for s in row['spans']), row['complete'], tuple(row['reasons']))


def gold_input(doc):
    return dict(session_id=doc['session_id'], messages=[dict(text=m['text'], complete=True, reasons=[],
                spans=[dict(type=e['type'], start=e['start'], end=e['end']) for e in doc['entities']
                       if e['message_id'] == m['id']]) for m in doc['messages']])


def summarize(run):
    source = read(run/'input-snapshot.json')
    rows, predictions, failures = [], [], []
    for row in source['records']:
        sid = row['session_id']
        if (run/'predictions'/(sid+'.json')).exists():
            rows.append(row)
            predictions.append(read(run/'predictions'/(sid+'.json')))
        elif (run/'failures'/(sid+'.json')).exists():
            failures.append(read(run/'failures'/(sid+'.json')))
    report = dict(total=len(source['records']), completed=len(rows), failed=len(failures),
                  failures=failures, scope='completed sessions only; failures never TN')
    if rows:
        expected = [dict(expected=r['expected_first_alert'], uncertain=r['final_uncertain']) for r in rows]
        report.update(alerts=measured(expected, [p['first_alert'] for p in predictions]),
                      extraction=extraction([r['gold'] for r in rows], [p['entities'] for p in predictions]),
                      linker=matched_linker_metrics([r['gold'] for r in rows], predictions))
    calls = [c for outcome in predictions + failures for c in outcome.get('calls', [])]
    fresh = [c for c in calls if not c['cache_hit']]
    durations = sorted(c['seconds'] for c in fresh)
    is_remote = read(run/'identity.json')['linker'] == 'openai-compatible'
    timing_scope = ('all attempted linker HTTP calls including failed sessions; cache hits excluded' if is_remote
                    else 'local linker callable only; cache hits excluded')
    def percentile(q):
        return durations[max(0, math.ceil(q * len(durations)) - 1)] if durations else None
    report['timing'] = dict(calls=len(calls), fresh_calls=len(fresh),
        response_received=sum(c.get('response_received', True) for c in fresh),
        p50_seconds=percentile(.50), p95_seconds=percentile(.95), p99_seconds=percentile(.99),
        quantile_method='nearest-rank', scope=timing_scope)
    dated = [c for c in fresh if c.get('started_at')]
    if dated:
        first = min(dated, key=lambda c: c['started_at'])
        report['timing']['first_request_seconds'] = first['seconds']
        report['timing']['first_request_started_at'] = first['started_at']
    if (run/'performance.json').exists():
        performance = read(run/'performance.json')
        report['performance'] = performance
        if not performance['resumed'] and not any(c['cache_hit'] for c in calls):
            seconds = performance['wall_seconds']
            report['performance'].update(attempt_rps=len(fresh)/seconds if seconds else None,
                response_rps=sum(c.get('response_received', True) for c in fresh)/seconds if seconds else None,
                completed_sessions_per_second=len(rows)/seconds if seconds else None)
    write(run/'baseline-metrics.json', report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', type=Path)
    parser.add_argument('--split', choices=['train', 'validation', 'test'], default='validation')
    parser.add_argument('--mode', choices=['gold', 'real-ner'], default='real-ner')
    methods = parser.add_mutually_exclusive_group()
    methods.add_argument('--linker', help='module:function; callable(request_dict) -> assignments_dict')
    methods.add_argument('--gliner25-dir', type=Path, help='Локальная модель GLiNER2.5 Decide (zero-shot)')
    parser.add_argument('--linker-weights', type=Path,
                        help='JSON для локального линкера; --linker задаёт фабрику predict')
    parser.add_argument('--no-local-cache', action='store_true',
                        help='Измерять каждый вызов локального линкера')
    methods.add_argument('--api-config', type=Path, help='OpenAI-compatible endpoint, модель и лимиты')
    parser.add_argument('--deployment-id', help='Не секрет: revision весов + версия backend + dtype')
    parser.add_argument('--env-file', type=Path, default=ROOT/'../../.env')
    parser.add_argument('--limit', type=int, help='Первые N сессий для отдельного пилота')
    parser.add_argument('--offset', type=int, default=0, help='Пропустить первые N сессий до применения limit')
    parser.add_argument('--dry-run', action='store_true', help='Проверить данные и конфиг без API и ключа')
    parser.add_argument('--report-only', action='store_true', help='Пересчитать метрики без API')
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--policy', type=Path)
    parser.add_argument('--context-messages', type=int, default=3)
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--session-workers', type=int, default=1,
                        help='Число параллельных сессий; сообщения внутри сессии идут последовательно')
    args = parser.parse_args()
    run = args.run.resolve()
    if not run.is_relative_to(ROOT/'data'):
        parser.error('Run must be under data/')
    if args.report_only:
        print(json.dumps(summarize(run), ensure_ascii=False))
        return
    if not args.package or not (args.linker or args.api_config or args.gliner25_dir):
        parser.error('Need --package and --linker, --gliner25-dir or --api-config')
    if (args.linker_weights or args.no_local_cache) and not args.linker:
        parser.error('--linker-weights and --no-local-cache require --linker')
    if args.session_workers < 1:
        parser.error('--session-workers must be positive')
    if args.limit is not None and args.limit <= 0:
        parser.error('--limit must be positive')
    if args.api_config and not args.deployment_id:
        parser.error('--api-config requires --deployment-id')
    package = args.package.resolve()
    manifest = read(package/'manifest.json')
    if manifest.get('synthetic_only') is not True:
        raise ValueError('Only explicitly synthetic packages are allowed')
    ner_path = f'{args.split}/inputs/ner.jsonl'
    if args.mode == 'real-ner' and ner_path not in manifest['files']:
        raise ValueError('Real-NER mode requires a manifest-pinned file: '+ner_path)
    for name, digest in manifest['files'].items():
        if sha(package/name) != digest:
            raise ValueError('Package file checksum mismatch: '+name)
    settings = api_settings(args.api_config, args.env_file, args.dry_run) if args.api_config else None
    if settings and settings.context_messages != args.context_messages:
        parser.error('API config and --context-messages must match')
    if args.linker:
        module_name, function_name = args.linker.split(':', 1)
        module = importlib.import_module(module_name)
        predict = getattr(module, function_name)
        if args.linker_weights:
            weights = args.linker_weights.read_bytes()
            predict = predict(json.loads(weights))
    policy_path = args.policy or package/'baseline-policy.json'
    policy = RiskPolicy.model_validate(read(policy_path))
    source_path = package/args.split/'targets/snapshot.json'
    source = read(source_path)
    if args.offset < 0:
        parser.error('--offset must be nonnegative')
    source['records'] = source['records'][args.offset:]
    if args.limit:
        source['records'] = source['records'][:args.limit]
    inputs = {r['session_id']: r for r in read(package/args.split/'inputs/sessions.json')}
    ner = {}
    if args.mode == 'real-ner':
        with (package/ner_path).open(encoding='utf-8') as stream:
            for line in stream:
                row = json.loads(line)
                ner[row['session_id']] = row
        if missing := {r['session_id'] for r in source['records']} - ner.keys():
            raise ValueError(f'Frozen NER is missing for {len(missing)} selected sessions')
    identity = dict(package_sha256=sha(package/'manifest.json'), split=args.split, mode=args.mode,
                    linker=args.linker or 'openai-compatible', policy_sha256=sha(policy_path),
                    context_messages=args.context_messages, runner_sha256=sha(Path(__file__)),
                    runtime_sha256={name: sha(ROOT/name) for name in ['src/session_pii/pipeline.py',
                        'src/session_pii/normalization.py', 'src/session_pii/gemma_linker.py', 'src/session_pii/risk.py']})
    identity['session_workers'] = args.session_workers
    identity['selected_session_ids'] = [row['session_id'] for row in source['records']]
    native = None
    if args.gliner25_dir:
        from session_pii import gliner25_linker
        identity.update(linker='gliner25-zero', linker_module_sha256=sha(Path(gliner25_linker.__file__)),
                        cutoff=gliner25_linker.CUTOFF, context_messages=0,
                        checkpoint={name: sha(args.gliner25_dir/name) for name in (
                            'model.safetensors', 'config.json', 'encoder_config/config.json',
                            'tokenizer.json', 'tokenizer_config.json')})
        if not args.dry_run:
            native = gliner25_linker.load_linker(args.gliner25_dir)
    elif settings:
        identity.update(api_config_sha256=sha(args.api_config), deployment_id=args.deployment_id,
                        model=settings.model, assignment_schema=settings.assignment_schema,
                        prompt_sha256=hashlib.sha256(GemmaLinker(settings).system_prompt.encode()).hexdigest())
    else:
        identity['linker_module_sha256'] = sha(Path(module.__file__))
        if args.linker_weights:
            identity['weights_sha256'] = hashlib.sha256(weights).hexdigest()
        if args.no_local_cache:
            identity['local_cache'] = False
    if args.dry_run:
        print(json.dumps(dict(status='dry-run', sessions=len(source['records']),
                              identity=identity, api_called=False), ensure_ascii=False))
        return
    if (run/'identity.json').exists():
        if not args.resume or read(run/'identity.json') != identity:
            raise ValueError('Use --resume with unchanged identity or a new run directory')
    write(run/'identity.json', identity)
    write(run/'baseline-policy.json', policy.model_dump())
    write(run/'input-snapshot.json', source)
    run.with_name(run.name+'-worker.pid').write_text(str(os.getpid()), encoding='ascii')
    done = failed = 0
    started_run = time.perf_counter()

    def process_row(row):
        remote = ChatCompletion(settings) if settings else None
        sid, calls = row['session_id'], []
        target = run/'predictions'/(sid+'.json')
        if target.exists():
            return True
        facts, previous, history, entities = (), Verdict(), (), []

        def complete(body):
            request = json.loads(body['messages'][-1]['content'])
            if remote is not None:
                key = hashlib.sha256((sid + json.dumps(body, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()
                cache = run/'api-response-cache'/(key+'.json')
                hit = cache.exists()
                started = time.perf_counter()
                call = dict(cache_hit=hit, message_id=request['message']['message_id'], response_received=False,
                            started_at=datetime.now(timezone.utc).isoformat())
                try:
                    if hit:
                        saved = read(cache)
                        if saved['request'] != body:
                            raise ValueError('API request cache collision')
                        response = saved['response']
                    else:
                        response = remote(body)
                        write(cache, dict(request=body, response=response, seconds=time.perf_counter()-started))
                    call['response_received'] = True
                    call['usage'] = response.get('usage', {})
                    return response
                finally:
                    call['seconds'] = 0.0 if hit else time.perf_counter()-started
                    calls.append(call)
            key = hashlib.sha256(json.dumps(request, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            cache = run/'request-cache'/(key+'.json')
            hit = not args.no_local_cache and cache.exists()
            start = time.perf_counter()
            if hit:
                saved = read(cache)
                if saved['request'] != request:
                    raise ValueError('Request cache collision')
                response = saved['response']
                elapsed = 0.0
            else:
                response = predict(request)
                elapsed = time.perf_counter()-start
                if not args.no_local_cache:
                    write(cache, dict(request=request, response=response, seconds=elapsed))
            calls.append(dict(seconds=elapsed, cache_hit=hit, message_id=request['message']['message_id']))
            return dict(choices=[dict(finish_reason='stop', message=dict(content=json.dumps(response)))])

        if native is not None:
            class TimedLinker:
                def link(self, message, candidates, known_facts):
                    start = time.perf_counter()
                    try:
                        return native.link(message, candidates, known_facts)
                    finally:
                        if candidates:
                            calls.append(dict(seconds=time.perf_counter()-start, cache_hit=False,
                                              message_id=message.message_id))
            linker = TimedLinker()
        else:
            linker = GemmaLinker(settings or GemmaSettings(api_key='offline-unused', base_url='http://localhost',
                                context_messages=args.context_messages), complete=complete)
        # One prompt/parser for local methods and configured OpenAI-compatible endpoints.
        detector = FrozenDetector(ner[sid] if args.mode == 'real-ner' else gold_input(row['gold']))
        pipeline = Pipeline(detector, EmptyDetector(), linker, RiskEvaluator(policy))
        index = 0
        try:
            for index, message in enumerate(inputs[sid]['messages'], 1):
                msg = Message(message_id=index, text=message['text'])
                step = pipeline.process(msg, facts, previous, session_id=sid, previous_messages=history)
                if not step.verdict.coverage_complete:
                    raise ValueError('Incomplete pipeline analysis: '+str(step.verdict.incomplete_reasons))
                facts, previous = step.facts, step.verdict
                history = (history+(msg,))[-args.context_messages:] if args.context_messages else ()
                entities.extend(dict(message_id=message['id'], start=e.start, end=e.end, type=e.type,
                                     person_id=e.person_id, service_contact=e.service_contact) for e in step.entities)
            write(target, dict(session_id=sid, status='complete', entities=entities,
                               first_alert=previous.first_alert_message_id, calls=calls))
            failure_path = run/'failures'/(sid+'.json')
            failure_path.unlink(missing_ok=True)
            return True
        except Exception as error:
            write(run/'failures'/(sid+'.json'), dict(session_id=sid, error_type=type(error).__name__,
                  error=str(error)[:400], message_index=index, calls=calls))
            return False

    with ThreadPoolExecutor(max_workers=args.session_workers) as executor:
        futures = [executor.submit(process_row, row) for row in source['records']]
        for future in as_completed(futures):
            if future.result():
                done += 1
            else:
                failed += 1
            write(run/'status.json', dict(stage='linker', sessions_total=len(source['records']),
                  sessions_completed=done, session_failures=failed, dataset_mode=args.mode,
                  updated_at=datetime.now(timezone.utc).isoformat()))
            if (done+failed) % 25 == 0:
                print(f'{done}/{len(source["records"])} complete; {failed} failed', flush=True)
    elapsed = time.perf_counter() - started_run
    write(run/'performance.json', dict(wall_seconds=elapsed, session_workers=args.session_workers,
          resumed=args.resume, scope='client wall time; excludes server startup; includes local processing'))
    report = summarize(run)
    write(run/'status.json', dict(stage='complete_with_failures' if report['failed'] else 'complete',
          sessions_total=report['total'], sessions_completed=report['completed'], session_failures=report['failed'],
          updated_at=datetime.now(timezone.utc).isoformat(), dataset_mode=args.mode))
    print(json.dumps({k: report[k] for k in ['total', 'completed', 'failed']}))


if __name__ == '__main__':
    main()
