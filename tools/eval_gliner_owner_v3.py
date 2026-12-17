"""Переигрывание назначений GLiNER на замороженных выходах энкодера."""
import sys
from copy import deepcopy
from gliner_owner_v3 import (BASE, MODEL, ROOT, SRC, SEED, rows, views, pair, owner_ids,
                             itertools, Counter, defaultdict, read, write)
from russian_profile_linker import ProfileLinker
from report_diverse_benchmark import matched_linker_metrics, metrics, RiskPolicy, replay_actual
from evaluate_random_linker import key
import torch

V2=ROOT/'data/experiments/russian-v2'
profile=ProfileLinker(read(V2/'profile.json'))
policy=RiskPolicy.model_validate(read(V2/'risk-policy.json'))
torch.set_num_threads(3)
torch.manual_seed(SEED)
pilot='--pilot' in sys.argv
folder=BASE/('pilot' if pilot else 'full')
folder.mkdir(exist_ok=True)
limits={'validation':96,'train':192,'test':96,'long':48,'free':24}
datasets={s:rows(s)[:limits[s] if pilot else None] for s in SRC}
ids=[r['session_id'] for rr in datasets.values() for r in rr]
assert len(set(ids))==len(ids)
cache={}
for path in sorted(BASE.glob('????????????????????????????????????????????????????????????????.pt')):
    batch,x=torch.load(path,weights_only=True,map_location='cpu')
    cache.update(zip(batch,x,strict=True))


def targets():
    pairs=Counter()
    for r in datasets['train']:
        assert r['split']=='train'
        clips=views(r)
        lookup={(e['message_id'],e['start'],e['end'],e['type']):set(owner_ids(e['person_id']))
                for e in r['gold']['entities']}
        for a,c in itertools.combinations(clips,2):
            x,y=lookup[key(a[0])],lookup[key(c[0])]
            if x and y:
                pairs[pair(a,c,2),int(x.isdisjoint(y))]+=1
    return pairs


def heads():
    # Исходная голова, сохранённая локально для данного эксперимента.
    from torch.nn import Sequential, Linear, ReLU, Dropout
    with torch.serialization.safe_globals([Sequential,Linear,ReLU,Dropout]):
        native=torch.load(BASE/'original.pt',weights_only=True,map_location='cpu').eval()
    fit=deepcopy(native).requires_grad_(True).train()
    counts=targets()
    x=torch.stack([cache[q] for q,_ in counts])
    y=torch.tensor([t for _,t in counts])
    f=torch.tensor(list(counts.values()),dtype=torch.float)
    totals=torch.bincount(y,weights=f)
    weights=f/totals[y]
    optimizer=torch.optim.AdamW(fit.parameters(),lr=.0003)
    for epoch in range(40):
        optimizer.zero_grad()
        for i in range(0,len(y),256):
            sl=slice(i,i+256)
            logits=fit(x[sl]).squeeze(-1)
            loss=torch.nn.functional.cross_entropy(logits,y[sl],reduction='none')
            ((loss*weights[sl]).sum()/weights.sum()).backward()
        optimizer.step()
    print('train classes',totals.tolist(),flush=True)
    torch.save(fit.state_dict(),folder/'head.pt')
    names=list(cache)
    with torch.no_grad():
        scores=[]
        for head in [native,fit.eval()]:
            probs=[]
            for i in range(0,len(names),256):
                batch=torch.stack([cache[q] for q in names[i:i+256]])
                probs.extend(head(batch).squeeze(-1).softmax(-1)[:,0].tolist())
            scores.append(dict(zip(names,probs,strict=True)))
    return scores


def features(r,scores):
    clips=views(r)
    hints=profile.predict(r['gold']['messages'],[a[0] for a in clips])
    result=[]
    for i,c in enumerate(clips):
        hint=hints[i]
        assert c[0]['start']==hint['start'] and c[0]['message_id']==hint['message_id']
        links=[]
        for j,a in enumerate(clips[:i]):
            q=pair(a,c,2)
            prior=bool(set(owner_ids(hints[j]['person_id'])) & set(owner_ids(hint['person_id'])))
            links.append((scores[0][pair(a,c,1)],scores[0][q],scores[1][q],float(prior)))
        result.append((c[0],hint,links))
    return result


def predict(items,variant,cut,margin):
    if variant=='roles':
        return dict(entities=[hint for _,hint,_ in items])
    people=defaultdict(list)
    entities=[]
    advanced=variant in ('rank','fit_rank')
    for i,(span,hint,links) in enumerate(items):
        scores=[]
        for person,history in people.items():
            if variant in ('masked','names','fit'):
                column={'masked':0,'names':1,'fit':2}[variant]
                score=max(links[j][column] for j in history)
            else:
                col=2 if variant=='fit_rank' else 1
                vals=[.6*links[j][col]+.4*links[j][3] for j in history]
                score=sum(vals)/len(vals)
            scores.append((score,person))
        scores.sort(key=lambda p:-p[0])
        service=advanced and hint['service_contact']
        if advanced and hint['person_id'] is None:
            owner=None
        elif advanced and isinstance(hint['person_id'],list):
            owner=[p for s,p in scores[:2]]
            while len(owner)<2:
                owner.append(f'p{i}-{len(owner)}')
        elif not scores or scores[0][0]<cut:
            owner=f'p{i}'
        elif advanced and len(scores)>1 and scores[0][0]-scores[1][0]<margin:
            owner=None
        else:
            owner=scores[0][1]
        for p in owner_ids(owner):
            people[p].append(i)
        entities.append(dict(span,person_id=owner,service_contact=service))
    return dict(entities=entities)


def evaluate(rr,items,cfg,final=False):
    pp=[predict(row,*cfg) for row in items]
    pairwise=matched_linker_metrics([r['gold'] for r in rr],pp)
    tp,fp,fn=[pairwise['counts'][k] for k in ['tp','fp','fn']]
    pairwise['f05']=5*tp/(5*tp+4*fp+fn) if tp else 0.
    if final:
        pairwise['alerts']=metrics(rr,[replay_actual(r,p,policy) for r,p in zip(rr,pp,strict=True)])
        pairwise['predicted']=Counter('service' if e['service_contact'] else 'unknown' if not e['person_id']
            else 'shared' if isinstance(e['person_id'],list) else 'single' for p in pp for e in p['entities'])
        pairwise['gaps']={'near':Counter(),'far':Counter()}
        for row,p in zip(rr,pp,strict=True):
            truth={(e['message_id'],e['start'],e['end'],e['type']):set(owner_ids(e['person_id']))
                   for e in row['gold']['entities']}
            pos={m['id']:i for i,m in enumerate(row['gold']['messages'])}
            def actual(e):
                return truth[e['message_id'],e['start'],e['end'],e['type']]
            for a,c in itertools.combinations(p['entities'],2):
                if not actual(a) or not actual(c):
                    continue
                same=bool(actual(a)&actual(c))
                linked=bool(set(owner_ids(a['person_id'])) & set(owner_ids(c['person_id'])))
                group='far' if abs(pos[a['message_id']]-pos[c['message_id']])>3 else 'near'
                pairwise['gaps'][group][('t' if same==linked else 'f')+('p' if linked else 'n')]+=1
        assert sum(pairwise['gaps'].values(),Counter())==pairwise['counts']
    return pairwise,pp


def main():
    scores=heads()
    rr=datasets['validation']
    assert all(r['split']=='validation' for r in rr)
    val=[features(r,scores) for r in rr]
    selected={'original':('masked',.15,0),'names_fixed':('names',.15,0),'roles':('roles',0,0)}
    runs=[]
    for v in ['masked','names','profile','rank','fit','fit_rank']:
        grid=[]
        for m in ([0,.05,.15] if v in ('rank','fit_rank') else [0]):
            for t in sorted(set([i/20 for i in range(21)]+[.01,.02,.03,.97,.98,.99])):
                cfg=(v,t,m)
                r,_=evaluate(rr,val,cfg)
                grid.append((cfg,r))
        runs.extend(grid)
        for obj in ['f1','f05']:
            selected[v+'_'+obj]=max(grid,key=lambda a:(a[1][obj] or 0,-a[1]['counts']['fp'],-abs(a[0][1]-.15)))[0]
    write(folder/'calibration.json',dict(selected=selected,validation=runs))
    result={}
    for split in ['validation','test','long','free']:
        rr=datasets[split]
        items=val if split=='validation' else [features(r,scores) for r in rr]
        result[split]={}
        preds={}
        for label,cfg in selected.items():
            r,pp=evaluate(rr,items,cfg,True)
            result[split][label]=r
            preds[label]={r['session_id']:p for r,p in zip(rr,pp,strict=True)}
            print(split,label,cfg,*(round(r[k] or 0,3) for k in ['precision','recall','f1']),
                  round(r['alerts']['timely']['f2'],3),r['counts']['fp'],flush=True)
        write(folder/(split+'-predictions.json'),preds)
    write(folder/'report.json',result)

if __name__=='__main__':
    main()
