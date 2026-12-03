"""Проверка загруженного HF-выпуска по SHA256 и чтением конфигураций."""
import argparse
import hashlib
import json
import os
from pathlib import Path

from prepare_hf_dataset import read, verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release', type=Path, required=True)
    parser.add_argument('--repo-id', required=True)
    parser.add_argument('--revision', default='v0.1')
    parser.add_argument('--env-file', type=Path, default=Path('.env'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    local = verify(args.release)
    from dotenv import load_dotenv
    load_dotenv(args.env_file, override=False)
    cache = args.output.resolve().parent / 'cache'
    os.environ.setdefault('HF_HUB_CACHE', str(cache / 'hub'))
    os.environ.setdefault('HF_DATASETS_CACHE', str(cache / 'datasets'))
    from huggingface_hub import HfApi, hf_hub_download
    from datasets import load_dataset
    token = os.environ.get('HF_TOKEN')
    if not token:
        parser.error('HF_TOKEN not configured')
    api = HfApi(token=token)
    info = api.dataset_info(args.repo_id, revision=args.revision)
    seal = read(args.release / 'release-sha256.json')
    expected = set(seal) | {'release-sha256.json'}
    remote = set(api.list_repo_files(args.repo_id, repo_type='dataset', revision=info.sha))
    if remote - {'.gitattributes'} != expected:
        raise ValueError('Remote file set differs from release')
    for name in sorted(expected):
        path = hf_hub_download(args.repo_id, name, repo_type='dataset', revision=info.sha,
                               token=token, cache_dir=str(cache))
        expected_hash = seal.get(name) if name in seal else hashlib.sha256((args.release / name).read_bytes()).hexdigest()
        if hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected_hash:
            raise ValueError('Remote hash differs: ' + name)
    loaded = {}
    for config in ('sessions', 'ner', 'ownership'):
        dataset = load_dataset(args.repo_id, config, revision=info.sha, token=token,
                               cache_dir=str(cache / 'datasets'))
        counts = {split: len(rows) for split, rows in dataset.items()}
        key = 'messages' if config == 'ner' else 'sessions'
        if counts != {split: value[key] for split, value in local['counts'].items()}:
            raise ValueError('Remote row counts differ: ' + config)
        loaded[config] = counts
    result = dict(status='passed', repo_id=args.repo_id, revision=args.revision,
                  commit=info.sha, private=info.private, hashed_files=len(expected), loaded=loaded)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
