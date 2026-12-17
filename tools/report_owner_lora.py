"""Подбор на validation и сравнение на полных и парных выборках."""
import shutil, subprocess, sys, time
from types import SimpleNamespace
from score_owner_lora import OUT, HEAD, RT, ROOT, SPLITS, inputs, directory, read, write, sha, load_scores
from report_diverse_benchmark import matched_linker_metrics, metrics, RiskPolicy, replay_actual, extraction, key
from session_pii.profile_decide import DecideProfile
from russian_profile_linker import ProfileLinker

PROFILE=OUT.parent/'russian-v2/profile.json'
FIXED=RiskPolicy.model_validate(read(PROFILE.parent/'risk-policy.json'))
LOCAL=RT/'data/owner-lora-v1'
VARIANTS={'zero':'masked','named':'names','zero_profile':'rank','head':'fit','head_profile':'fit_rank',
          'lora':'fit','lora_profile':'fit_rank'}


def parity(cfg,model,rows,pp,scores):
    linker=DecideProfile(model,lambda q:[scores[x] for x in q],*cfg[1:])
    for row,p in zip(rows,pp,strict=True):
        d=row['gold']
        state=None
        observed=[]
        for m in d['messages']:
            spans=[SimpleNamespace(**e) for e in d['entities'] if e['message_id']==m['id']]
            result,state=linker.advance(SimpleNamespace(message_id=m['id'],text=m['text']),spans,state)
            observed.extend(zip(result.person_ids,result.service_contacts,strict=True))
        expected=[(tuple(v) if isinstance(v:=e['person_id'],list) else v,e['service_contact']) for e in p['entities']]
        assert observed==expected


def train_grid(ev,rr,items,v):
    assert all(r['split']=='validation' for r in rr)
    if v=='masked':
        return (v,.15,0)
    def candidates():
        for margin in ([0,.05,.15] if v in ('rank','fit_rank') else [0]):
            for cut in sorted({i/20 for i in range(21)}|{.01,.02,.03,.97,.98,.99}):
                cfg=(v,cut,margin)
                m,_=ev.evaluate(rr,items,cfg)
                yield (m['f05'],-m['counts']['fp'],-abs(cut-.15)),cfg
    return max(candidates(),key=lambda x:x[0])[1]


def fit_risk(name,rr,pp):
    run=LOCAL/name
    src=directory('validation')
    run.mkdir(parents=True,exist_ok=True)
    for file in ['input-snapshot.json','baseline-policy.json']:
        shutil.copyfile(src/file,run/file)
    base=RiskPolicy.model_validate(read(run/'baseline-policy.json'))
    for r,p in zip(rr,pp,strict=True):
        sid=r['session_id']
        write(run/'predictions'/(sid+'.json'),dict(status='complete',entities=p['entities'],session_id=sid,
                                                   first_alert=replay_actual(r,p,base)))
    assert len(list((run/'predictions').glob('*.json')))==len(rr)
    old=read(run/'calibration/report.json') if (run/'calibration/report.json').exists() else {}
    if (old.get('prediction_sha256')!={p.stem:sha(p) for p in (run/'predictions').glob('*.json')}
        or old.get('snapshot_sha256')!=sha(run/'input-snapshot.json')
        or old.get('baseline_sha256')!=sha(run/'baseline-policy.json')):
        subprocess.run([sys.executable,'-X','utf8',str(RT/'tools/calibrate_cached_risk.py'),
                        '--run',str(run),'--allow-incomplete','--seed','20261201','--trials','1500'],check=True)
    report=read(run/'calibration/report.json')
    assert report['test_used'] is False and report['sessions']==len(rr)
    return RiskPolicy.model_validate(read(run/'calibration/recommended-policy.json'))


def bundle(name,cfg,policy):
    dest=OUT/'bundles'/name
    dest.mkdir(exist_ok=True,parents=True)
    shutil.copyfile(HEAD,dest/'head.pt')
    shutil.copyfile(PROFILE,dest/'profile.json')
    lora=name=='lora_profile'
    if lora:
        shutil.copyfile(OUT/'adapter.pt',dest/'adapter.pt')
    write(dest/'risk.json',policy.model_dump())
    write(dest/'linker.json',dict(lora=lora,cutoff=cfg[1],margin=cfg[2]))


def measure(rr,pp,policy):
    gold=[r['gold'] for r in rr]
    def alerts(pol):
        return metrics(rr,[replay_actual(r,p,pol) for r,p in zip(rr,pp,strict=True)])
    return dict(n=len(rr),link=matched_linker_metrics(gold,pp),alerts=alerts(policy) if policy else None,
                fixed=alerts(FIXED),ner=extraction(gold,[p['entities'] for p in pp])['micro'])


def run(names):
    if any(k in VARIANTS for k in names):
        import eval_gliner_owner_v3 as ev
        z={k:v[0] for k,v in load_scores('base').items()}
        t={k:v[1] for k,v in load_scores('lora' if names[0].startswith('lora') else 'base').items()}
    cfg,policies={},{}
    for split in SPLITS:
        rr,clean=inputs(split)
        if names[0] in VARIANTS:
            items=[ev.features(row,[z,t]) for row in clean]
        for name in names:
            rows=rr
            if name in VARIANTS:
                if split=='validation':
                    cfg[name]=train_grid(ev,rr,items,VARIANTS[name])
                pp=[ev.predict(row,*cfg[name]) for row in items]
                if name in ('head_profile','lora_profile'):
                    parity(cfg[name],ev.profile,clean,pp,t)
            else:
                src=directory(split,name)
                if not (src/'status.json').exists() or not read(src/'status.json')['stage'].startswith('complete'):
                    continue
                if (split,name)!=('free','profile'):
                    assert read(src/'input-snapshot.json')['records']==rr
                pmap={p.stem:read(p) for p in (src/'predictions').glob('*.json')}
                rows=[r for r in rr if r['session_id'] in pmap]
                pp=[pmap[r['session_id']] for r in rows]
                if name!='gemma':
                    assert len(pp)==len(rr)
            mapped={r['session_id']:p for r,p in zip(rows,pp,strict=True)}
            for r,c in zip(rr,clean,strict=True):
                if r['session_id'] in mapped:
                    assert sorted(map(key,mapped[r['session_id']]['entities']))==sorted(map(key,c['gold']['entities']))
            if split=='validation' and len(rows)>=.9*len(rr):
                policies[name]=fit_risk(name,rows,pp)
                if name in ('head_profile','lora_profile'):
                    bundle(name,cfg[name],policies[name])
            if not pp:
                continue
            policy=policies.get(name)
            result=measure(rows,pp,policy)
            print(name,split,len(rows),cfg.get(name),result['link']['f1'],(result['alerts'] or result['fixed'])['timely']['f2'],flush=True)
            write(OUT/'pred'/split/(name+'.json'),mapped)
            write(OUT/'reports'/split/(name+'.json'),dict(**result,config=cfg.get(name),policy=policy.model_dump() if policy else None))


def summarize():
    result={}
    for split in SPLITS:
        rr,_=inputs(split)
        full={p.stem:read(p) for p in (OUT/'reports'/split).glob('*.json')}
        common={}
        if 'gemma' in full:
            g=read(OUT/'pred'/split/'gemma.json')
            rows=[r for r in rr if r['session_id'] in g]
            for name,report in full.items():
                pp=read(OUT/'pred'/split/(name+'.json'))
                policy=RiskPolicy.model_validate(report['policy']) if report['policy'] else None
                common[name]=measure(rows,[pp[r['session_id']] for r in rows],policy)
        result[split]=dict(full=full,paired=common)
    write(OUT/'report.json',result)


if __name__=='__main__':
    if 'summary' in sys.argv:
        summarize()
    else:
        for stage,names in [('cached',['nb','profile','gemma']),('base',list(VARIANTS)[:5]),('lora',list(VARIANTS)[5:]),('gemma',['gemma'])]:
            if len(sys.argv)>1 and stage not in sys.argv:
                continue
            if stage in ('base','lora'):
                while not (OUT/(stage+'-done.json')).exists():
                    time.sleep(15)
            if stage=='gemma':
                while not all((p:=directory(s,'gemma')/'status.json').exists() and read(p)['stage'].startswith('complete') for s in SPLITS):
                    time.sleep(30)
            run(names)
            summarize()
