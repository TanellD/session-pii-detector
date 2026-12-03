"""Входы и метрики архива cheap-linker-benchmark для оценщика Caila."""

import hashlib
import json
from zipfile import ZipFile


def load_package(path, split, mode):
    from run_linker_benchmark import FrozenDetector, gold_input
    from session_pii.risk import RiskPolicy

    with ZipFile(path) as archive:
        names = [name for name in archive.namelist() if name.split('/')[-1] == 'manifest.json']
        if len(names) != 1:
            raise ValueError('Ожидается архив cheap-linker-benchmark с одним манифестом данных')
        manifest_bytes = archive.read(names[0])
        manifest = json.loads(manifest_bytes)
        if manifest.get('version') != 'cheap-linker-benchmark-v1' or manifest.get('synthetic_only') is not True:
            raise ValueError('Ожидается синтетический cheap-linker-benchmark-v1')
        if split not in manifest['splits']:
            raise ValueError(f'В архиве отсутствует split {split}')
        prefix = names[0].removesuffix('manifest.json')

        def checked(name):
            data = archive.read(prefix + name)
            if hashlib.sha256(data).hexdigest() != manifest['files'][name]:
                raise ValueError(f'Контрольная сумма в архиве не совпадает для {name}')
            return data

        source = json.loads(checked(f'{split}/targets/snapshot.json'))
        inputs = json.loads(checked(f'{split}/inputs/sessions.json'))
        policy = RiskPolicy.model_validate_json(checked('baseline-policy.json'))
        ner = [json.loads(line) for line in checked(f'{split}/inputs/ner.jsonl').splitlines()] if mode == 'real-ner' else []

    if source.get('synthetic_only') is not True or source['version'] != manifest['dataset_version']:
        raise ValueError('Версия или признак синтетического snapshot не совпадает с манифестом')
    records = source['records']
    ids = {row['session_id'] for row in records}
    by_id = {row['session_id']: row for row in inputs}
    frozen_by_id = {row['session_id']: row for row in ner}
    if len(ids) != len(records) or len(inputs) != len(ids) or set(by_id) != ids or len(ids) != manifest['splits'][split]['sessions']:
        raise ValueError('Сессии snapshot и входных сообщений не совпадают')
    if mode == 'real-ner' and (set(frozen_by_id) != ids or len(ner) != len(ids)):
        raise ValueError('Сессии выгрузки NER не совпадают с входом')

    prepared = {}
    for row in records:
        sid = row['session_id']
        gold = row['gold']
        messages = by_id[sid]['messages']
        frozen = frozen_by_id[sid] if mode == 'real-ner' else gold_input(gold)
        if len(messages) != len(frozen['messages']) or messages != gold['messages']:
            raise ValueError(f'Сообщения NER, входа и snapshot не совпадают для {sid}')
        if mode == 'real-ner' and [(m['id'], m['text']) for m in messages] != [
                (m['message_id'], m['text']) for m in frozen['messages']]:
            raise ValueError(f'ID или тексты сообщений NER не совпадают для {sid}')
        prepared[sid] = (sid, messages, FrozenDetector(frozen))

    identity = dict(dataset=manifest['dataset_version'], package=manifest['version'],
                    package_sha256=hashlib.sha256(manifest_bytes).hexdigest(), mode=mode)
    return records, prepared, policy, identity


def match_metrics(records, results):
    from calibrate_cached_risk import measured
    from evaluate_gemma_linker import matched_linker_metrics
    from evaluate_random_linker import extraction

    predictions = [results[row['session_id']] for row in records]
    gold = [row['gold'] for row in records]
    expected = [dict(expected=row['expected_first_alert'], uncertain=row['final_uncertain']) for row in records]
    return dict(linker=matched_linker_metrics(gold, predictions),
                alerts=measured(expected, [row['first_alert'] for row in predictions]),
                extraction=extraction(gold, [row['entities'] for row in predictions]))
