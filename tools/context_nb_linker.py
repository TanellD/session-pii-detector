"""Наивный Байес для роли атрибута в порядке появления людей в сессии."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re

VERSION = 'context-nb-v1'
TRAIN = 'train/targets/linker-supervised.jsonl'
TOKEN = re.compile(r'[а-яё]+', re.IGNORECASE)


def features(request, candidate):
    """Маскируем значения всех кандидатов, сохраняя слова вокруг текущего."""
    text = request['message']['text'].casefold().replace('ё', 'е')
    for span in request['candidates']:
        start, end = span['start'], span['end']
        text = text[:start] + ' ' * (end - start) + text[end:]
    left = TOKEN.findall(text[:candidate['start']])[-6:]
    right = TOKEN.findall(text[candidate['end']:])[:3]
    return [f"type={candidate['type']}", *('left=' + word for word in left),
            *('right=' + word for word in right)]


def role(assignment, people):
    if assignment['service_contact']:
        return 'service'
    if not assignment['owners']:
        return 'unknown'
    slots = []
    for owner in assignment['owners']:
        if owner.startswith('new:'):
            slots.append(len(people) + int(owner.split(':')[1]))
        else:
            slots.append(people.index(owner) + 1)
    return ','.join(str(slot) for slot in sorted(slots))


def train(package):
    manifest = json.loads((package / 'manifest.json').read_text(encoding='utf-8'))
    data = (package / TRAIN).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if manifest.get('synthetic_only') is not True or digest != manifest['files'][TRAIN]:
        raise ValueError('Require verified synthetic training data')
    counts = Counter()
    tokens = defaultdict(Counter)
    for line in data.splitlines():
        row = json.loads(line)
        request = row['request']
        people = [person['person_id'] for person in request['known_people']]
        targets = {a['candidate_id']: a for a in row['target']['assignments']}
        for candidate in request['candidates']:
            label = role(targets[candidate['candidate_id']], people)
            counts[label] += 1
            tokens[label].update(features(request, candidate))
    return dict(version=VERSION, train_sha256=digest, counts=counts, tokens=tokens)


def load(model):
    if model['version'] != VERSION:
        raise ValueError('Unexpected context model revision')
    # Мультиномиальный наивный Байес со сглаживанием Лапласа.
    vocabulary = set().union(*model['tokens'].values())
    prior = {label: math.log(count) for label, count in model['counts'].items()}
    scores = {}
    for label, counts in model['tokens'].items():
        denominator = sum(counts.values()) + len(vocabulary)
        scores[label] = {word: math.log((counts.get(word, 0) + 1) / denominator) for word in vocabulary}

    def predict(request):
        people = sorted(request['known_people'], key=lambda p: min(f['message_id'] for f in p['facts']))
        slots = {i: p['person_id'] for i, p in enumerate(people, 1)}
        assignments = []
        for candidate in request['candidates']:
            words = features(request, candidate)
            values = {label: prior[label] + sum(weights.get(word, 0) for word in words)
                      for label, weights in scores.items()}
            label = max(values, key=values.get)
            owners = []
            if label not in {'service', 'unknown'}:
                for slot in map(int, label.split(',')):
                    if slot not in slots:
                        slots[slot] = f'new:{len(slots) - len(people) + 1}'
                    owners.append(slots[slot])
            service = label == 'service' and candidate['type'] in {'phone', 'email'}
            assignments.append(dict(candidate_id=candidate['candidate_id'], owners=owners, service_contact=service))
        return dict(assignments=assignments)

    return predict


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(Path(__file__).resolve().parents[1] / 'data') or output.exists():
        parser.error('Use a new weights file under data/')
    model = train(args.package)
    payload = json.dumps(model, ensure_ascii=False, sort_keys=True).encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('xb') as stream:
        stream.write(payload)
    print(VERSION, hashlib.sha256(payload).hexdigest(), len(payload), model['counts'])


if __name__ == '__main__':
    main()
