"""План загрузки HF по умолчанию; --upload создаёт новый приватный dataset repo."""
import argparse
import json
from pathlib import Path
import re

from prepare_hf_dataset import read, verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release', type=Path, required=True)
    parser.add_argument('--repo-id', required=True)
    parser.add_argument('--tag', default='v0.1')
    parser.add_argument('--env-file', type=Path, default=Path('.env'))
    parser.add_argument('--upload', action='store_true')
    parser.add_argument('--resume', action='store_true', help='Продолжить загрузку в существующий приватный repo')
    args = parser.parse_args()
    if not re.fullmatch(r'[\w.-]+/[\w.-]+', args.repo_id):
        parser.error('Expected account/dataset')
    report = verify(args.release)
    print(json.dumps(dict(action='upload' if args.upload else 'dry-run', repo_id=args.repo_id,
                          private=True, tag=args.tag, verification=report), ensure_ascii=False, indent=2), flush=True)
    if not args.upload:
        return
    if read(args.release / 'release-summary.json')['license'] == 'pending':
        parser.error('Choose the dataset license and rebuild before uploading')
    from dotenv import load_dotenv
    from huggingface_hub import HfApi
    import os
    load_dotenv(args.env_file, override=False)
    token = os.environ.get('HF_TOKEN')
    if not token:
        parser.error('HF_TOKEN must be available from .env; do not pass tokens in CLI')
    api = HfApi(token=token)
    if args.resume:
        info = api.dataset_info(args.repo_id)
        if not info.private:
            parser.error('Resume requires a private repository')
        expected = set(read(args.release / 'release-sha256.json')) | {'release-sha256.json', '.gitattributes'}
        if set(api.list_repo_files(args.repo_id, repo_type='dataset')) - expected:
            parser.error('Remote contains files outside this release; inspect before resuming')
    else:
        api.create_repo(repo_id=args.repo_id, repo_type='dataset', private=True, exist_ok=False)
    print('Private dataset repository ready; uploading verified release.', flush=True)
    commit = api.upload_folder(repo_id=args.repo_id, repo_type='dataset', folder_path=str(args.release),
                               commit_message='data: publish frozen synthetic session dataset')
    print('Upload committed; creating release tag.', flush=True)
    api.create_tag(repo_id=args.repo_id, repo_type='dataset', tag=args.tag, revision=commit.oid)
    print(json.dumps(dict(url=f'https://huggingface.co/datasets/{args.repo_id}', commit=commit.oid,
                          tag=args.tag, private=True)))


if __name__ == '__main__':
    main()
