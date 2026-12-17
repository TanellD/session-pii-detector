"""Совместный поиск по F2-timely с ограничениями FP0 на validation."""
from collections import defaultdict
from itertools import groupby
import json
import shutil
import sys
import numpy as np
from report_owner_lora import (OUT, RiskPolicy, inputs, load_scores, parity, measure,
                               read, write)
from tune_runtime_risk import kinds, policy_from, objective, Fact, owner_ids, RiskEvaluator
from calibrate_cached_risk import RED, DERIVED
import eval_gliner_owner_v3 as ev

DEST=OUT/'joint'
BUNDLE=OUT/'bundles/lora_profile'
OLD=RiskPolicy.model_validate(read(BUNDLE/'risk.json'))
KEYS=sorted(OLD.weights)
RAW=[i for i,k in enumerate(KEYS) if k not in RED|DERIVED]
ACTIVE=[i for i,k in enumerate(KEYS) if k not in RED]
SEED=171226
LIMITS=(5,10,15,20,100)
ORIGINAL=np.array([round(100*OLD.weights[k]) for k in KEYS]+[50,50],dtype=np.int32)
assert OLD.person_threshold==OLD.unknown_threshold==.5
GRID=[(t/100,m) for t in sorted(set(range(0,101,5))|{1,2,3,39,41,59,61,97,98,99})
      for m in (0,.05,.15)]
GRID.extend((1-d*10**-n,m) for n in range(3,8) for d in (8,6,4,3,2,1) for m in (0,.05,.15))


def risk(params):
    return policy_from((params[:-2],int(params[-2]),int(params[-1])),OLD,KEYS,'joint-owner-v1')


def events(r,p):
    """Сохраняем только обновления владельцев. Первый алерт сохраняется навсегда."""
    msgs={m['id']:(i,m['text']) for i,m in enumerate(r['gold']['messages'],1)}
    people=defaultdict(list)
    evaluator=RiskEvaluator(OLD)
    for mid,group in groupby(p['entities'],lambda e:e['message_id']):
        i,text=msgs[mid]
        touched=set()
        for e in group:
            f=Fact(e['type'],text[e['start']:e['end']],e['person_id'],'x',i,e.get('service_contact',False))
            for person in owner_ids(f.person_id) or (None,):
                people[person].append(f)
                touched.add(person)
        for person in sorted(touched,key=str):
            facts=tuple(people[person])
            unknown=person is None
            rules=evaluator.assess(facts,unknown=unknown).rules
            if 'red_rule' in rules or 'combination_rule' in rules:
                yield i,None
                return
            counts=kinds(facts,unknown)
            yield i,tuple(counts[k] for k in KEYS)+(-int(not unknown),-int(unknown))


class Search:
    def __init__(self,rr):
        assert rr and all(r['split']=='validation' for r in rr)
        self.rows=rr
        self.gold=np.array([r['expected_first_alert'] or 0 for r in rr])
        self.neg=(self.gold==0)&np.array([not r['final_uncertain'] for r in rr])
        self.total=int(self.neg.sum())
        self.best={}
        self.cache={}
        self.trials=0
        self.floor=self.total

    def compile(self,pp):
        lookup={}
        indices=[]
        times=[]
        starts=[]
        for r,p in zip(self.rows,pp,strict=True):
            key=(r['session_id'],tuple((tuple(e['person_id']) if isinstance(e['person_id'],list)
                else e['person_id'],e['service_contact']) for e in p['entities']))
            if key not in self.cache:
                self.cache[key]=list(events(r,p))
            starts.append(len(times))
            indices.append(0)
            times.append(32767)
            for i,x in self.cache[key]:
                indices.append(0 if x is None else lookup.setdefault(x,len(lookup)+1))
                times.append(i)
        self.starts=np.array(starts)
        self.times=np.array(times,dtype=np.int16)
        self.index=np.array(indices)
        self.matrix=np.array(list(lookup),dtype=np.int32)
        self.mandatory=int(np.count_nonzero(self.predict(np.zeros_like(ORIGINAL))[self.neg]))
        self.floor=min(self.floor,self.mandatory)

    def predict(self,w):
        flags=np.empty(len(self.matrix)+1,dtype=bool)
        flags[0]=True
        flags[1:]=self.matrix@w>0
        first=np.minimum.reduceat(np.where(flags[self.index],self.times,32767),self.starts)
        first[first==32767]=0
        return first

    def score(self,w):
        self.trials+=1
        y=self.predict(w)
        fp=int(np.count_nonzero(y[self.neg]))
        f2,session=objective(self.gold,y)
        return f2,session,-fp,-int(np.abs(w-ORIGINAL).sum())

    def search(self,cut,margin,pp,seeds):
        self.compile(pp)
        if cut==.8 and margin==0:
            self.previous_mandatory=self.mandatory
        best={}
        def visit(w):
            rank=self.score(w)
            for cap in LIMITS:
                if -rank[2]*100<=cap*self.total and (cap not in best or rank>best[cap][0]):
                    best[cap]=(rank,w)
        for w in seeds:
            visit(w)
        for cap in LIMITS:
            if cap not in best:
                continue
            for _ in range(2):
                before=best[cap][0]
                for j in [len(KEYS),len(KEYS)+1,*ACTIVE]:
                    current=best[cap][1]
                    if j>=len(KEYS):
                        values=range(int(current[RAW].max()),201,5)
                    else:
                        values=range(5,(100 if j not in RAW else min(100,min(current[-2:])))+1,5)
                    for val in values:
                        w=current.copy()
                        w[j]=val
                        visit(w)
                if best[cap][0]==before:
                    break
        for cap,(rank,w) in best.items():
            full=rank+(-abs(cut-.8),-margin)
            if cap not in self.best or full>self.best[cap][0]:
                self.best[cap]=(full,dict(cut=cut,margin=margin,policy=risk(w).model_dump(),
                    f2=rank[0],session=rank[1],fp=-rank[2],mandatory=self.mandatory))


def seeds():
    rng=np.random.default_rng(SEED)
    out=[ORIGINAL]
    for p in range(45,106,5):
        for u in range(45,106,5):
            w=ORIGINAL.copy()
            w[-2:]=p,u
            out.append(w)
    for _ in range(1200):
        w=ORIGINAL.copy()
        w[ACTIVE]=rng.integers(1,11,len(ACTIVE))*5
        w[-2:]=rng.integers(10,21,2)*5
        out.append(w)
    w=ORIGINAL.copy()
    w[ACTIVE]=5
    w[-2:]=200
    return out+[w]


def fit(rr,items):
    search=Search(rr)
    candidates=seeds()
    for i,(cut,margin) in enumerate(GRID,1):
        pp=[ev.predict(row,'fit_rank',cut,margin) for row in items]
        search.search(cut,margin,pp,candidates)
        if i%10==0 or i==len(GRID):
            print(i,len(GRID),'mandatory floor',search.floor,'validation',
                  {cap:round(v[1]['f2'],4) for cap,v in search.best.items()},flush=True)
    selected={str(k):v[1] for k,v in search.best.items()}
    write(DEST/'selection.json',dict(seed=SEED,limits=LIMITS,denominator=search.total,floor=search.floor,
          previous_mandatory=search.previous_mandatory,configurations=len(GRID),evaluations=search.trials,selected=selected))
    return selected


def main():
    z={k:v[0] for k,v in load_scores('base').items()}
    t={k:v[1] for k,v in load_scores('lora').items()}
    report={}
    for split in ('validation','test','long','free'):
        rr,clean=inputs(split)
        items=[ev.features(row,[z,t]) for row in clean]
        if split=='validation':
            selected=read(DEST/'selection.json')['selected'] if '--replay' in sys.argv else fit(rr,items)
        report[split]={}
        for label,c in dict(previous=dict(cut=.8,margin=0,policy=OLD.model_dump()),**selected).items():
            cfg=('fit_rank',c['cut'],c['margin'])
            pp=[ev.predict(row,*cfg) for row in items]
            policy=RiskPolicy.model_validate(c['policy'])
            metrics=measure(rr,pp,policy)
            a=metrics['alerts']
            if label=='previous':
                assert json.loads(json.dumps(a))==read(OUT/'reports'/split/'lora_profile.json')['alerts']
            elif split=='validation':
                assert a['timely']['f2']==c['f2'] and a['fp0_numerator']==c['fp']
                assert a['fp0']<=int(label)/100
            if label in ('10','20','100'):
                parity(cfg,ev.profile,clean,pp,t)
            metrics['mandatory_fp0_count']=sum(
                any(x is None for _,x in events(r,p))
                for r,p in zip(rr,pp,strict=True)
                if r['expected_first_alert'] is None and not r['final_uncertain'])
            assert metrics['mandatory_fp0_count']<=a['fp0_numerator']
            if split=='validation' and label!='previous':
                assert metrics['mandatory_fp0_count']==c['mandatory']
            report[split][label]=metrics
            print(split,label,cfg,round(a['timely']['f2'],4),a['fp0_numerator'],a['fp0_denominator'],flush=True)
        write(DEST/'report.json',report)
    for label,c in selected.items():
        bundle=DEST/('bundle-'+label)
        bundle.mkdir(exist_ok=True)
        for file in ['head.pt','adapter.pt','profile.json']:
            shutil.copyfile(BUNDLE/file,bundle/file)
        write(bundle/'linker.json',dict(lora=True,cutoff=c['cut'],margin=c['margin']))
        write(bundle/'risk.json',c['policy'])


if __name__=='__main__':
    main()
