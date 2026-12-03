"""Подготовка и проверка отдельного выпуска HF; исходные данные не изменяются."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil

ROOT = Path(__file__).resolve().parents[1]
SPLITS = ('train', 'validation', 'test')
VERSION = 'session-benchmark-2400-v5'
LICENSES = {'pending', 'cc-by-4.0', 'cc0-1.0'}
REPORTS = ('manifest.json', 'readiness.json', 'frozen-sha256.json',
           'coverage-report.json', 'validation-report.json', 'export-validation.json',
           'text-overlap-audit.json', 'generation-plan.json', 'review-provenance.json',
           'author-review.md', 'calculator-assessments.json', 'address-enrichment.json')


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def contained(root, relative):
    name = relative.replace('\\', '/')
    pure = PurePosixPath(name)
    if pure.is_absolute() or '..' in pure.parts or ':' in name:
        raise ValueError('Unsafe relative path')
    target = (root / name).resolve()
    if not target.is_relative_to(root.resolve()) or target.is_symlink():
        raise ValueError('Path escapes release')
    return target


def check_source(source):
    manifest, ready = read(source / 'manifest.json'), read(source / 'readiness.json')
    if manifest['version'] != VERSION or manifest.get('synthetic_only') is not True:
        raise ValueError('Expected frozen synthetic v5')
    if ready.get('benchmark_ready') is not True or ready.get('structural_validation') != 'passed':
        raise ValueError('Dataset is not ready')
    if ready.get('export_validation') != 'passed':
        raise ValueError('Exports are not validated')
    seal = read(source / 'frozen-sha256.json')
    for name, expected in seal.items():
        if digest(contained(source, name)) != expected:
            raise ValueError('Frozen artifact changed: ' + name)
    return manifest


def write_lines(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in records), encoding='utf-8')


def summarize(source):
    result = {}
    all_ids = set()
    for split in SPLITS:
        sessions = read(source / split / 'sessions.json')
        gold = read(source / split / 'gold.json')
        if [s['session_id'] for s in sessions] != [g['session_id'] for g in gold]:
            raise ValueError('Session/gold mismatch')
        ids = [s['session_id'] for s in sessions]
        if len(set(ids)) != len(ids) or all_ids.intersection(ids):
            raise ValueError('Duplicate session IDs across splits')
        all_ids.update(ids)
        for s, g in zip(sessions, gold):
            if s['messages'] != g['messages']:
                raise ValueError('Gold text mismatch')
            messages = {m['id']: m['text'] for m in g['messages']}
            for entity in g['entities']:
                if not 0 <= entity['start'] < entity['end'] <= len(messages[entity['message_id']]):
                    raise ValueError('Invalid span')
        result[split] = dict(sessions=len(sessions), messages=sum(len(s['messages']) for s in sessions),
                             mentions=sum(len(g['entities']) for g in gold),
                             types=dict(sorted(Counter(e['type'] for g in gold for e in g['entities']).items())))
    return result


def prepare(source, output, license_id='pending', repo_id='ACCOUNT/DATASET'):
    source, output = source.resolve(), output.resolve()
    if license_id not in LICENSES:
        raise ValueError('Unsupported license')
    if not re.fullmatch(r'[\w.-]+/[\w.-]+', repo_id):
        raise ValueError('Expected account/dataset')
    if not output.is_relative_to(ROOT / 'data') or output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError('Use a new independent release directory under root data/')
    if output.exists():
        raise ValueError('Output already exists; use a new directory')
    manifest = check_source(source)
    counts = summarize(source)
    output.mkdir(parents=True)
    for split in SPLITS:
        for name in ('sessions.json', 'gold.json', 'ner.jsonl', 'linker-supervised.jsonl', 'alerts.jsonl'):
            target = output / 'original' / split / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / split / name, target)
        sessions = read(source / split / 'sessions.json')
        gold = read(source / split / 'gold.json')
        write_lines(output / 'sessions' / f'{split}.jsonl', sessions)
        ner_target = output / 'ner' / f'{split}.jsonl'
        ner_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / split / 'ner.jsonl', ner_target)
        # Отдельная совместимая с Arrow проекция; исходный union сохранён в original/.
        normalized = []
        for document in gold:
            record = dict(session_id=document['session_id'], messages=document['messages'], entities=[])
            for entity in document['entities']:
                value = entity['person_id']
                owners = value if isinstance(value, list) else [] if value is None else [value]
                record['entities'].append({**{k: v for k, v in entity.items() if k != 'person_id'}, 'owners': owners})
            normalized.append(record)
        write_lines(output / 'ownership' / f'{split}.jsonl', normalized)
    for name in REPORTS:
        shutil.copyfile(source / name, output / name)
    # Документация фиксируется из того же worktree, где лежит замороженный набор.
    producer = next((p for p in source.parents if (p / 'tools/build_session_benchmark.py').is_file()), None)
    if producer is None:
        raise ValueError('Producer checkout with annotation documentation not found')
    for name in ('docs/data/annotation-guidelines.md', 'docs/data/schema.md', 'docs/kb/metrics.md',
                 'docs/data/synthetic-session-generation-policy.md'):
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(producer / name, target)
    table = '\n'.join(f"| {split} | {v['sessions']} | {v['messages']} | {v['mentions']} |" for split, v in counts.items())
    template = (ROOT / 'docs/data/dataset-card.md').read_text(encoding='utf-8')
    template = template.replace('{{SPLIT_TABLE}}', table)
    license_line = '' if license_id == 'pending' else f'license: {license_id}\n'
    template = template.replace('{{LICENSE_METADATA}}', license_line)
    template = template.replace('{{LICENSE_TEXT}}', 'Не выбрана. До выбора лицензии публичный выпуск не подготовлен.' if license_id == 'pending' else license_id)
    template = template.replace('ACCOUNT/DATASET', repo_id).replace('REVISION', 'v0.1')
    (output / 'README.md').write_text(template, encoding='utf-8')
    if license_id != 'pending':
        url = 'https://creativecommons.org/licenses/by/4.0/' if license_id == 'cc-by-4.0' else 'https://creativecommons.org/publicdomain/zero/1.0/'
        (output / 'LICENSE.md').write_text(
            '# Лицензия данных\n\n' + license_id + '\n\nУсловия: ' + url + '\n\n'
            'Авторство: команда проекта session-pii-detector.\n'
            'Источник: https://huggingface.co/datasets/' + repo_id + '\n'
            'Версия данных: ' + VERSION + '\n'
            'При изменении данных отмечайте изменения и сохраняйте указание источника.\n', encoding='utf-8')
    (output / 'REPRODUCE.md').write_text(
        '# Проверка выпуска\n\nИз репозитория session-pii-detector:\n\n```powershell\n'
        'python -X utf8 tools/prepare_hf_dataset.py verify --release ПУТЬ_К_ВЫПУСКУ\n```\n\n'
        'Проверка пересчитывает состав JSONL и SHA256. Схема, политика разметки и метрики — в docs/.\n', encoding='utf-8')
    shutil.copyfile(Path(__file__), output / 'prepare_hf_dataset.py')
    report = dict(version=VERSION, license=license_id, repo_id=repo_id, counts=counts,
                  source_manifest_sha256=digest(source / 'manifest.json'),
                  annotation_policy_version=manifest['annotation_policy_version'],
                  privacy_review='pending_human_review',
                  notes='Automated checks do not prove absence of real personal data.')
    write_json(output / 'release-summary.json', report)
    seal = {p.relative_to(output).as_posix(): digest(p) for p in sorted(output.rglob('*')) if p.is_file()}
    write_json(output / 'release-sha256.json', seal)
    return verify(output)


def verify(release):
    release = release.resolve()
    seal = read(release / 'release-sha256.json')
    actual = {p.relative_to(release).as_posix() for p in release.rglob('*') if p.is_file()}
    if actual != set(seal) | {'release-sha256.json'}:
        raise ValueError('Unexpected or missing files in release')
    for name, expected in seal.items():
        if digest(contained(release, name)) != expected:
            raise ValueError('Release artifact changed: ' + name)
    report = read(release / 'release-summary.json')
    if summarize(release / 'original') != report['counts']:
        raise ValueError('Release counts differ from original gold')
    for split in SPLITS:
        sessions = [json.loads(line) for line in (release / 'sessions' / f'{split}.jsonl').read_text(encoding='utf-8').splitlines()]
        ner = [json.loads(line) for line in (release / 'ner' / f'{split}.jsonl').read_text(encoding='utf-8').splitlines()]
        original = read(release / 'original' / split / 'sessions.json')
        if sessions != original or len(sessions) != report['counts'][split]['sessions']:
            raise ValueError('Invalid sessions export')
        if len(ner) != report['counts'][split]['messages']:
            raise ValueError('Invalid NER export')
        expected_ner = [json.loads(line) for line in (release / 'original' / split / 'ner.jsonl').read_text(encoding='utf-8').splitlines()]
        if ner != expected_ner:
            raise ValueError('NER differs from original')
    # Узкий поиск секретов; не является детектором реальных ПДн.
    pattern = re.compile(r'(?<!\w)(?:hf_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16})(?!\w)')
    for name in seal:
        if pattern.search(contained(release, name).read_text(encoding='utf-8')):
            raise ValueError('Possible secret in file: ' + name)
    return dict(status='verified', version=report['version'], license=report['license'], counts=report['counts'], files=len(seal))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    build = sub.add_parser('prepare')
    build.add_argument('--source', type=Path, required=True)
    build.add_argument('--output', type=Path, required=True)
    build.add_argument('--license', choices=sorted(LICENSES), default='pending')
    build.add_argument('--repo-id', default='ACCOUNT/DATASET')
    check = sub.add_parser('verify')
    check.add_argument('--release', type=Path, required=True)
    args = parser.parse_args()
    result = prepare(args.source, args.output, args.license, args.repo_id) if args.action == 'prepare' else verify(args.release)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
