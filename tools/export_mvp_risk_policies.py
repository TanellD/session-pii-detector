"""Экспорт зафиксированных политик validation из агрегатов финального MVP, без API."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def normalized_bytes(path):
    return path.read_bytes().replace(b'\r\n',b'\n')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=ROOT/'deliverables/03-mvp-2026-12-04-v5/sources.json')
    parser.add_argument('--output',type=Path,default=ROOT/'configs')
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    evidence=json.loads(args.source.read_text(encoding='utf-8'))
    manifest=dict(source='deliverables/03-mvp-2026-12-04-v5/sources.json',
        source_sha256=hashlib.sha256(normalized_bytes(args.source)).hexdigest(),
        source_hash_encoding='UTF-8 with LF line endings',
        scope='frozen validation policies; not a new fit or a change of runtime defaults',policies={})
    for model in ('gemma','gigachat'):
        policy=evidence['calibration'][model]
        assert set(policy)=={'version','person_threshold','unknown_threshold','weights'}
        target=args.output/f'runtime-risk-{model}-validation-joint.json'
        content=(json.dumps(policy,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
        if args.check:
            assert normalized_bytes(target)==content, f'Policy differs from frozen source: {target.name}'
        else:
            args.output.mkdir(parents=True,exist_ok=True)
            target.write_bytes(content)
        manifest['policies'][model]=dict(file=target.name,sha256=hashlib.sha256(content).hexdigest())
    target=args.output/'mvp-risk-provenance.json'
    if args.check:
        assert json.loads(target.read_text(encoding='utf-8'))==manifest,'Provenance differs'
    else:
        target.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('Frozen Gemma and GigaChat validation policies '+('verified' if args.check else 'exported'))


if __name__=='__main__': main()
