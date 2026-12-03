"""Полный array-v3 validation/test: один зафиксированный контракт, без подбора промпта."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

from run_linker_benchmark import ROOT, read, write, api_settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', required=True)
    parser.add_argument('--pod-id', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() or not output.is_relative_to(ROOT / 'data'):
        parser.error('Use a new output under data/')
    output.mkdir(parents=True)
    config = read(ROOT / 'configs/linker-runpod-gigachat3-validation-array-v3.json')
    config.update(base_url=args.base_url, version='gigachat-array-v3-full-20261203')
    write(output / 'api-config.json', config)
    settings = api_settings(output / 'api-config.json', ROOT / '../../.env')
    request = Request(settings.base_url + '/models', headers={'Authorization':'Bearer ' + settings.api_key,
                      'User-Agent':'Mozilla/5.0 session-pii-benchmark/1.0'})
    for attempt in range(90):
        try:
            with urlopen(request, timeout=10) as response:
                if not any(m['id'] == settings.model for m in json.load(response)['data']):
                    raise ValueError('Unexpected served model')
            break
        except (URLError, TimeoutError):
            if attempt % 6 == 0:
                print('Waiting for model API; no generation warmup', flush=True)
            time.sleep(10)
    else:
        raise TimeoutError('Startup deadline exceeded')
    package = ROOT / '../session-adapter-integration/data/experiments/cheap-linker-benchmark-v1-2026-11-26'

    def execute(name, command):
        write(output / 'status.json', dict(stage=name, command=command))
        print('Starting ' + name, flush=True)
        with (output / (name + '.log')).open('w', encoding='utf-8') as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=1800)
        print('Finished ' + name, flush=True)

    for split in ['validation', 'test']:
        execute(split, [sys.executable, '-u', '-X', 'utf8', str(ROOT / 'tools/run_linker_benchmark.py'),
                '--package', str(package), '--split', split, '--mode', 'real-ner',
                '--api-config', str(output / 'api-config.json'), '--deployment-id', args.pod_id + '-array-v3',
                '--session-workers', '4', '--run', str(output / split)])
        if split == 'validation':
            execute('fit', [sys.executable, '-u', '-X', 'utf8', str(ROOT / 'tools/calibrate_gigachat_run.py'),
                           'fit', '--run', str(output / split), '--selection', str(output / 'selection.json')])
    execute('evaluate', [sys.executable, '-u', '-X', 'utf8', str(ROOT / 'tools/calibrate_gigachat_run.py'),
                        'evaluate', '--run', str(output / 'test'), '--selection', str(output / 'selection.json'),
                        '--output', str(output / 'calibrated-test.json')])
    write(output / 'status.json', dict(stage='complete'))


if __name__ == '__main__':
    main()
