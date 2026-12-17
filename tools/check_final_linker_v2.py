"""Парный бутстрэп по сессиям при фиксированных параметрах и проверка FP0."""
import numpy as np
from final_linker_v2 import DEST, features, predict, read, write, RiskPolicy
from report_diverse_benchmark import replay_actual


def compare(split, spec, report):
    rows, items = features(split)
    n = len(rows)
    weights = np.random.default_rng(171226).multinomial(n, np.full(n, 1/n), size=3000)
    scores = {}
    for name in ('head_profile', 'lora_profile'):
        cfg = spec['candidates'][name]['config']
        policy = RiskPolicy.model_validate(cfg['policy'])
        pp = predict(items, name, cfg['cut'], cfg['margin'])
        counts = []
        for row, p in zip(rows, pp, strict=True):
            gold = row['expected_first_alert']
            pred = replay_actual(row, p, policy)
            counts.append([gold is not None and pred == gold,
                           pred is not None and (gold is None or pred < gold),
                           gold is not None and (pred is None or pred > gold),
                           gold is None and not row['final_uncertain'] and pred is not None])
        expected = report[name]['full']['alerts']
        totals = np.sum(counts, axis=0)
        assert list(totals) == [expected['timely'][k] for k in ('tp','fp','fn')] + [expected['fp0_numerator']]
        tp, fp, fn, _ = (weights @ np.asarray(counts, dtype=np.int64)).T
        scores[name] = 5*tp / (5*tp + fp + 4*fn)
    return np.quantile(100*(scores['head_profile'] - scores['lora_profile']), [.025, .975]).tolist()


if __name__ == '__main__':
    spec = read(DEST/'selection.json')
    report = read(DEST/'metrics.json')
    result = {}
    for split in ('validation', 'test', 'long', 'free'):
        result[split] = compare(split, spec, report[split])
        print(split, result[split], flush=True)
    write(DEST/'bootstrap.json', result)
