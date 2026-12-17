"""Объёмы и диапазоны длин для презентаций. Запуск из корня проекта."""
from pathlib import Path
import json


def report(label, rows):
    lengths = [len(r['messages']) for r in rows]
    print(label, len(rows), min(lengths), max(lengths))


if __name__ == '__main__':
    root = Path('data/releases')
    old = []
    for src in sorted((root/'session-benchmark-2400-v5-hf-final/sessions').glob('*.jsonl')):
        old.extend(json.loads(line) for line in src.read_text(encoding='utf8').splitlines())
    report('Исходный корпус', old)
    for name in ('session-diverse-3600-v2', 'session-long-context-v2',
                 'session-workshops-192-v2', 'free-dialogues-200-v1'):
        rows = []
        for src in sorted((root/name).glob('*/inputs/sessions.json')):
            part = json.loads(src.read_text(encoding='utf8'))
            report(name + '/' + src.parts[-3], part)
            rows.extend(part)
        report(name, rows)
