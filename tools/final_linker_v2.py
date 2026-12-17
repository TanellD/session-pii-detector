"""Сопоставление линкеров на фиксированных спанах Diverse v2, Workshops и Free200."""
from collections import Counter
from itertools import combinations
from joint_owner_risk import (OUT, Search, seeds, GRID, read, write, load_scores,
                              ev, inputs, RiskPolicy, measure, owner_ids)
from report_diverse_benchmark import key
from diverse_benchmark import ROOT

DEST=ROOT/'data/experiments/final-linker-v2'
FIXED=['nb','profile','gemma']
VAR={'zero':'masked','named':'names','head':'fit','zero_profile':'rank','head_profile':'fit_rank',
     'lora':'fit','lora_profile':'fit_rank'}


def cached(name,s):
    return read(OUT/'pred'/s/(name+'.json'))


def features(split):
    rr,clean=inputs(split)
    z=load_scores('base')
    zero={q:v[0] for q,v in z.items()}
    head={q:v[1] for q,v in z.items()}
    lora={q:v[1] for q,v in load_scores('lora').items()}
    return rr,[[ev.features(row,[zero,h]) for row in clean] for h in [head,lora]]


def predict(items,name,cut,margin):
    return [ev.predict(row,VAR[name],cut,margin) for row in items[int(name.startswith('lora'))]]


def select():
    rr,items=features('validation')
    candidates=seeds()
    result={}
    for name in FIXED+list(VAR):
        if name in FIXED:
            pp=cached(name,'validation')
            rows=[r for r in rr if r['session_id'] in pp]
            search=Search(rows)
            search.search(0.,0.,[pp[r['session_id']] for r in rows],candidates)
        else:
            rows=rr
            search=Search(rows)
            for cut,margin in GRID:
                if margin and not name.endswith('profile'):
                    continue
                search.search(cut,margin,predict(items,name,cut,margin),candidates)
        cap=20 if 20 in search.best else 100
        config=search.best[cap][1]
        result[name]=dict(cap=cap,config=config,n=len(rows),neg=search.total,
                          floor=search.floor,evaluations=search.trials)
        print(name,cap,config['cut'],config['margin'],config['f2'],config['fp'],search.total,flush=True)
        write(DEST/'validation-search.json',result)
    eligible=[k for k,d in result.items() if d['cap']==20 and d['n']==len(rr)]
    winner=max(eligible,key=lambda k:(result[k]['config']['f2'],result[k]['config']['session']))
    print('selected',winner,flush=True)
    write(DEST/'selection.json',dict(selected=winner,candidates=result))


def multi(rows,pp):
    counts=Counter()
    subset=[]
    for r,p in zip(rows,pp,strict=True):
        g={key(e):owner_ids(e['person_id']) for e in r['gold']['entities']}
        if len({v[0] for v in g.values() if len(v)==1})<2:
            continue
        counts['gold']+=1
        pairs=[(g[key(e)][0],set(owner_ids(e['person_id']))) for e in p['entities'] if len(g.get(key(e),()))==1]
        if len({a for a,_ in pairs})<2:
            continue
        subset.append((r,p))
        counts['eligible']+=1
        counts['collapse']+=int(len(pairs[0][1])==1 and all(b==pairs[0][1] for _,b in pairs))
        counts['exact']+=int(all(len(b)==1 for _,b in pairs) and all((a==c)==(b==d) for (a,b),(c,d) in combinations(pairs,2)))
        counts['unassigned']+=int(not any(b for _,b in pairs))
    return counts


def evaluate():
    spec=read(DEST/'selection.json')
    report={}
    for s in ['validation','test','long','free']:
        rr,items=features(s)
        masks=set(cached('gemma',s))
        data={}
        for name,d in spec['candidates'].items():
            cfg=d['config']
            policy=RiskPolicy.model_validate(cfg['policy'])
            if name in FIXED:
                pp=cached(name,s)
            else:
                pp={r['session_id']:p for r,p in zip(rr,predict(items,name,cfg['cut'],cfg['margin']),strict=True)}
            assert masks<=pp.keys()
            for r,row in zip(rr,items[0],strict=True):
                if r['session_id'] in pp:
                    assert Counter(key(e[0]) for e in row)==Counter(map(key,pp[r['session_id']]['entities']))
            def run(ids):
                rows=[r for r in rr if r['session_id'] in ids]
                preds=[pp[r['session_id']] for r in rows]
                return dict(**measure(rows,preds,policy),multi=multi(rows,preds))
            full=run(pp)
            paired=full if masks==pp.keys() else run(masks)
            if s=='validation':
                assert cfg['f2']==full['alerts']['timely']['f2'] and cfg['fp']==full['alerts']['fp0_numerator']
            data[name]=dict(full=full,paired=paired)
            print(s,name,round(full['alerts']['timely']['f2'],4),round(full['alerts']['fp0'],4),flush=True)
            if name==spec['selected']:
                write(DEST/'predictions'/(s+'.json'),pp)
        report[s]=data
        write(DEST/'metrics.json',report)


if __name__=='__main__':
    select()
    evaluate()
