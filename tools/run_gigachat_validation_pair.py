"""GigaChat: проверка нового контракта и парный validation на одном endpoint."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

from run_linker_benchmark import ROOT, api_settings, read, write


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', type=Path, required=True)
    parser.add_argument('--array-config', type=Path, required=True)
    parser.add_argument('--keyed-config', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--env-file', type=Path, default=ROOT / '../../.env')
    parser.add_argument('--reuse-pilot', action='store_true', help='Повторно проверить сохранённый pilot без новых запросов')
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / 'data'):
        parser.error('Output must be under data/')
    settings = api_settings(args.keyed_config, args.env_file)
    request = Request(settings.base_url.rstrip('/') + '/models', headers={
        'Authorization': 'Bearer ' + settings.api_key, 'User-Agent': 'Mozilla/5.0 session-pii-benchmark/1.0'})
    ready = False
    for attempt in range(90):
        try:
            with urlopen(request, timeout=10) as response:
                models = json.load(response)['data']
            if not any(row['id'] == settings.model for row in models):
                raise ValueError('Unexpected served model')
            ready = True
            break
        except (URLError, TimeoutError):
            if attempt % 6 == 0:
                print('Waiting for model API; no generation warmup', flush=True)
            time.sleep(10)
    if not ready:
        raise TimeoutError('Model API unavailable within startup deadline')
    runs = [('keyed-v2-pilot', args.keyed_config, 5),
            ('array-v1', args.array_config, None), ('keyed-v2', args.keyed_config, None)]
    for name, config, limit in runs:
        run = output / name
        reuse = bool(limit and args.reuse_pilot and run.exists())
        if run.exists() and not reuse:
            raise ValueError('Existing run would mix experiments: ' + str(run))
        command = [sys.executable, '-u', '-X', 'utf8', str(ROOT / 'tools/run_linker_benchmark.py'),
                   '--package', str(args.package.resolve()), '--split', 'validation', '--mode', 'real-ner',
                   '--api-config', str(config.resolve()), '--deployment-id',
                   'gigachat3-e228ea0-vllm0112-bf16-a40-c4-' + name,
                   '--session-workers', '4', '--run', str(run), '--env-file', str(args.env_file.resolve())]
        if limit:
            command += ['--limit', str(limit)]
        write(output / 'orchestration.json', dict(stage=name, command=command))
        print('Starting ' + name, flush=True)
        if not reuse:
            with (output / (name + '.log')).open('w', encoding='utf-8') as log:
                subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=3600)
        report = read(run / 'baseline-metrics.json')
        print(json.dumps(dict(stage=name, total=report['total'], completed=report['completed'], failed=report['failed'])), flush=True)
        if limit:
            import jsonschema
            unexpected = [row for row in report['failures'] if row['error'] != 'Unresolved cross-type overlap']
            if unexpected or not report['timing']['fresh_calls']:
                raise ValueError('New schema pilot failed; inspect saved outcomes before full runs')
            for file in (run / 'api-response-cache').glob('*.json'):
                cached = read(file)
                choice = cached['response']['choices'][0]
                if choice['finish_reason'] != 'stop':
                    raise ValueError('Incomplete pilot generation')
                jsonschema.validate(json.loads(choice['message']['content']),
                                    cached['request']['response_format']['json_schema']['schema'])
    write(output / 'orchestration.json', dict(stage='complete', runs=[name for name, _, _ in runs]))


if __name__ == '__main__':
    main()
