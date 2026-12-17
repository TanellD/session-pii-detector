"""Минимальный архив теста CPU. Закрытый список входов, только синтетика."""
from pathlib import Path
import json
import tarfile
from stress_linker_v2 import ROOT, RT, DEST, EXP, read

FILES={
    ROOT:['tools/stress_linker_v2.py','tools/russian_profile_linker.py','tools/checkpoint_runtime/profile_decide.py',
          'configs/gliner-lora-profile-fp20-v1.json'],
    RT:['benchmarks/adapter/'+s for s in ('__init__.py','adapter.py','adapter_contract.py','adapter_rules.py','_rules_impl.py')]
       +['benchmarks/pii_smoke/'+s for s in ('config.json','phone_format.py','prepare.py','regex_detector.py')]
       +['tools/'+s+'.py' for s in ('annotation_contract','annotation_calculator','ownership','estimate_occupation_candidates')]
       +['src/session_pii/'+s+'.py' for s in ('__init__','components','models','risk','normalization','detectors',
                                           'adapter_revision','adapter_revision_v2','pipeline','observability')]
       +['requirements-gliner-cpu.txt'],
    EXP:['russian-v2/profile.json','gliner-owner-v3/full/head.pt','owner-lora-v1/adapter.pt'],
    DEST:['selection.json','stress-input.json']
}
SETUP="""set -eu
python -m pip install --quiet --index-url https://download.pytorch.org/whl/cpu torch==2.15.0
python -m pip install --quiet -r outputs/pr63-gliner25-zero/requirements-gliner-cpu.txt 'gliner2==2.2.0' 'peft==0.17.1' 'accelerate==1.10.1' 'pydantic>=2,<3' protobuf
python outputs/pr63-gliner25-zero/benchmarks/pii_smoke/prepare.py --config outputs/pr63-gliner25-zero/benchmarks/pii_smoke/config.json --output outputs/session-adapter-integration/outputs/gliner-prepared
python - <<'PY'
from pathlib import Path
import hashlib,json
from huggingface_hub import hf_hub_download
ner=Path('outputs/session-adapter-integration/outputs/gliner-prepared')
weights=ner/'model.safetensors'
if weights.is_symlink() and not weights.exists():
    manifest=json.loads((ner/'manifest.json').read_text())
    target=Path(hf_hub_download(manifest['model'],weights.name,revision=manifest['revision'],local_files_only=True)).resolve(strict=True)
    weights.unlink()
    weights.symlink_to(target)
root=Path('data/experiments/gliner25-ownership-2026-12-14/model')
for name,expected in json.loads(Path('configs/gliner-lora-profile-fp20-v1.json').read_text())['base_sha256'].items():
    with open(root/name,'rb') as stream:
        if hashlib.file_digest(stream,'sha256').hexdigest()!=expected:
            raise ValueError(name)
PY
python tools/monitor_cpu_memory.py >mem.log &
monitor=$!
trap 'kill "$monitor" 2>/dev/null || true' EXIT
python tools/stress_linker_v2.py --label runpod --matrix 1x1,1x4,2x2,4x1
cat /sys/fs/cgroup/memory.events >memory.events
"""


def main():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--http',action='store_true')
    http=parser.parse_args().http
    # Упаковываем только проверенные файлы модели. Ревизия на HF может измениться.
    import hashlib
    base=EXP/'gliner25-ownership-2026-12-14/model'
    hashes=read(ROOT/'configs/gliner-lora-profile-fp20-v1.json')['base_sha256']
    for name,expected in hashes.items():
        path=base/name
        if not path.resolve().is_relative_to(base.resolve()) or path.is_symlink():
            raise ValueError(name)
        with path.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=expected:
                raise ValueError(name)
    FILES[base]=list(hashes)
    FILES[ROOT].append('tools/monitor_cpu_memory.py')
    src=ROOT/'data/releases/session-diverse-3600-v2'
    assert read(src/'manifest.json')['synthetic_only']
    docs=[[m['text'] for m in r['messages']] for r in read(src/'validation/inputs/sessions.json')[:12]]
    assert docs==read(DEST/'stress-input.json')
    assert read(DEST/'selection.json')['selected'] in ('lora_profile','head_profile','profile','zero_profile')
    script=SETUP
    if http:
        # Снимок сервиса эксперимента хранится вместе с результатами вне Git.
        # Не подменяем его текущим API из main при повторной упаковке.
        FILES[ROOT].append('tools/stress_http_checkpoint.py')
        frozen=DEST/'http-runtime'
        FILES[frozen]=['tools/annotation_contract.py','configs/runtime-risk-policy.json']
        FILES[frozen].extend('src/session_pii/'+mod+'.py' for mod in
                             ('__init__','app','components','models','pipeline','risk','risk_slots','service'))
        FILES[DEST].extend('bundle/'+item for item in ('profile.json','linker.json','risk.json','head.pt'))
        assert not read(DEST/'bundle/linker.json')['lora']
        script=SETUP.split('python tools/monitor_cpu_memory.py')[0]+(
            'python -m pip install --quiet fastapi uvicorn httpx\n'
            'python tools/stress_http_checkpoint.py --workers 4 --threads 2 '
            '--clients 4 8 16 32 --repeat 6 --label runpod32\n'
            'cat /sys/fs/cgroup/memory.events >memory.events\n')
    mode='http' if http else 'cpu'
    setup=DEST/f'start-{mode}.sh'
    setup.write_text(script,encoding='utf8',newline='\n')
    if http and not all((frozen/f).is_file() for f in FILES[frozen]):
        raise FileNotFoundError('Нужен снимок HTTP из архива эксперимента в '+str(frozen))
    with tarfile.open(DEST/f'runpod-{mode}-replay.tar.gz','w:gz',compresslevel=1) as archive:
        archive.add(setup,arcname=setup.name)
        for folder,files in FILES.items():
            for filename in files:
                path=folder/filename
                assert path.is_file() and not path.is_symlink()
                archive.add(path,arcname=path.relative_to(frozen if http and folder==frozen else ROOT).as_posix(),recursive=False)


if __name__=='__main__':
    main()
