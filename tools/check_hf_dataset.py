"""Офлайн-проверка загрузки HF-конфигураций и сохранности их содержимого."""
import argparse
import json
from pathlib import Path

from prepare_hf_dataset import SPLITS, read, verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release', type=Path, required=True)
    args = parser.parse_args()
    release = args.release.resolve()
    report = verify(release)
    from datasets import load_dataset
    from huggingface_hub import DatasetCard
    card = DatasetCard.load(str(release / 'README.md'))
    configs = card.data.to_dict()['configs']
    assert {c['config_name'] for c in configs} == {'sessions', 'ner', 'ownership'}
    loaded = {}
    for config in configs:
        name = config['config_name']
        files = {item['split']: str(release / item['path']) for item in config['data_files']}
        dataset = load_dataset('json', data_files=files, cache_dir=str(release.parent / '.hf-check-cache'))
        for split in SPLITS:
            expected = [json.loads(line) for line in Path(files[split]).read_text(encoding='utf-8').splitlines()]
            assert list(dataset[split]) == expected, (name, split, 'Arrow conversion changed values')
            if name == 'ownership':
                gold = read(release / 'original' / split / 'gold.json')
                for document, original in zip(expected, gold):
                    assert document['session_id'] == original['session_id']
                    assert document['messages'] == original['messages']
                    assert len(document['entities']) == len(original['entities'])
                    for entity, source in zip(document['entities'], original['entities']):
                        owner = source['person_id']
                        owners = owner if isinstance(owner, list) else [] if owner is None else [owner]
                        assert entity['owners'] == owners
                        assert {k: v for k, v in entity.items() if k != 'owners'} == {k: v for k, v in source.items() if k != 'person_id'}
        loaded[name] = {split: len(dataset[split]) for split in SPLITS}
    print(json.dumps(dict(status='passed', version=report['version'], loaded=loaded), indent=2))


if __name__ == '__main__':
    main()
