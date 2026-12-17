"""Парные срезы по длине диалога и расстоянию между атрибутами."""
from collections import Counter
from itertools import combinations
from pathlib import Path
from report_diverse_benchmark import read, write, matched_linker_metrics, metrics, replay_actual, RiskPolicy, key
from evaluate_random_linker import owner_ids

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/experiments'
EXP = DATA / 'final-linker-v2'
METHODS = ('head_profile', 'nb', 'gemma')
BUCKETS = [(2, 8), (9, 20), (21, 49), (50, 100)]


def pairs(rows, preds):
    stats = Counter()
    for row, pred in zip(rows, preds, strict=True):
        found = {key(e): set(owner_ids(e['person_id'])) for e in pred['entities']}
        order = {m['id']: i for i, m in enumerate(row['gold']['messages'])}
        hits = [(order[e['message_id']], set(owner_ids(e['person_id'])), found[key(e)])
                for e in row['gold']['entities'] if key(e) in found and owner_ids(e['person_id'])]
        stats['multi'] += len({next(iter(g)) for _, g, _ in hits if len(g) == 1}) >= 2
        for (i,a,x),(j,b,y) in combinations(hits, 2):
            if a & b:
                gap = 'far' if abs(i-j)>3 else 'near'
                stats[gap] += 1
                stats[gap+'_hit'] += bool(x & y)
                if not x or not y:
                    stats[gap+'_unknown'] += 1
    return dict(stats)


def score(rows, predictions, policy=None):
    pred = [predictions[r['session_id']] for r in rows]
    link = matched_linker_metrics([r['gold'] for r in rows],pred)
    gap = pairs(rows,pred)
    assert gap.get('near_hit',0)+gap.get('far_hit',0)==link['counts'].get('tp',0)
    out = dict(n=len(rows), link=link, gap=gap)
    if policy:
        alerts = metrics(rows,[replay_actual(r,p,policy) for r,p in zip(rows,pred,strict=True)])
        out['timely'] = alerts['timely']
    return out


def main():
    old = read(DATA/'transfer-2400-lora-v1/test-ner.json')['gemma']
    source = ROOT/'outputs/session-adapter-integration/data/experiments/cheap-linker-benchmark-v1-2026-11-26/test'
    prev = read(source/'targets/snapshot.json')['records']
    result = {'old': score([r for r in prev if r['session_id'] in old],old)}
    assert result['old']['n']==443 and round(result['old']['link']['f1'],4)==.991
    spec = read(EXP/'selection.json')['candidates']
    report = read(EXP/'metrics.json')
    for s,folder in [('test','session-diverse-3600-v2'),('long','session-workshops-192-v2'),('free','free-dialogues-200-v1')]:
        rr = read(ROOT/'data/releases'/folder/'test/targets/snapshot.json')['records']
        pp = {k:read(DATA/'owner-lora-v1/pred'/s/(k+'.json')) for k in ('nb','gemma')}
        pp['head_profile'] = read(EXP/'predictions'/(s+'.json'))
        rows = [r for r in rr if r['session_id'] in pp['gemma']]
        result[s] = {}
        for k in METHODS:
            pol = RiskPolicy.model_validate(spec[k]['config']['policy'])
            v = score(rows,pp[k],pol)
            expected = report[s][k]['paired']
            assert v['link']['f1']==expected['link']['f1'] and v['timely']['f2']==expected['alerts']['timely']['f2']
            result[s][k] = v
            if s=='test':
                v['groups'] = {}
                for low,high in BUCKETS:
                    sub = [r for r in rows if low<=len(r['gold']['messages'])<=high]
                    v['groups'][f'{low}–{high}'] = score(sub,pp[k],pol)
                for label in ('tp','fp','fn'):
                    assert sum(x['timely'][label] for x in v['groups'].values())==v['timely'][label]
    write(EXP/'length.json',result)
    for name,v in [('old', result['old'])]+[(s+' '+k,result[s][k]) for s in ['test','long','free'] for k in METHODS]:
        print(name,v['n'],v['link']['counts'],v['gap'])
        for group,x in v.get('groups',{}).items():
            print(group,x['n'],round(x['timely']['f2'],4),round(x['link']['f1'],4),x['gap'])


if __name__=='__main__':
    main()
