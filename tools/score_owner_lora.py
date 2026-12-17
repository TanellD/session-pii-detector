"""Оценка на спанах детектора без доступа к назначениям других линкеров."""
from train_owner_lora import OUT, HEAD, MODEL, ROOT, torch, gl, views, pair, combinations, read, write, time, sys, sha
from diverse_benchmark import RT
from copy import deepcopy
import hashlib
import session_pii
session_pii.__path__.append(str(ROOT/'tools/checkpoint_runtime'))
sys.path.insert(0,str(ROOT))
from session_pii.profile_decide import merge_adapter

SPLITS={'validation':720,'test':720,'long':192,'free':200}


def directory(split,method='nb'):
    return RT/'data'/('free-dialogues-200-v1' if split=='free' else 'russian-v2')/f'{method}-real-ner-{split}'


def inputs(split):
    d=directory(split)
    rr=read(d/'input-snapshot.json')['records']
    assert len(rr)==SPLITS[split]
    out=[]
    for r in rr:
        p=read(d/'predictions'/(r['session_id']+'.json'))
        ents=[{k:e[k] for k in ('message_id','type','start','end')} for e in p['entities']]
        out.append(dict(gold=dict(messages=r['gold']['messages'],entities=ents)))
    return rr,out


def queries():
    allq=set()
    named=set()
    for split in SPLITS:
        for row in inputs(split)[1]:
            for a,c in combinations(views(row),2):
                named.add(pair(a,c,2))
                allq.add(pair(a,c,1))
    return allq|named,named


def load_scores(stage):
    scores={}
    for path in (OUT/stage).glob('*.json'):
        scores.update(read(path))
    return scores


@torch.inference_mode()
def main():
    from gliner2 import AutoExtractor
    import eval_gliner_owner_v3 as ev
    torch.set_num_threads(5)
    both,named=queries()
    print('pairs',len(both),len(named),'cached',len(both & ev.cache.keys()),flush=True)
    model=AutoExtractor.from_pretrained(str(MODEL/'model'),map_location='cpu',local_files_only=True).eval()
    model.requires_grad_(False)
    head=deepcopy(model.classifier)
    head.load_state_dict(torch.load(HEAD,map_location='cpu',weights_only=True))
    def probs(x):
        return [h(x).squeeze(-1).softmax(-1)[:,0].tolist() for h in (model.classifier,head)]
    for stage,qs in [('base',both),('lora',named)]:
        if stage=='lora':
            while not (OUT/'adapter.pt').exists():
                time.sleep(10)
            merge_adapter(model,torch.load(OUT/'adapter.pt',map_location='cpu',weights_only=True))
        else:
            existing=sorted(qs & ev.cache.keys())
            result={}
            for i in range(0,len(existing),256):
                batch=existing[i:i+256]
                result.update(zip(batch,zip(*probs(torch.stack([ev.cache[q] for q in batch]))),strict=True))
            write(OUT/stage/'cache.json',result)
        pending=sorted(qs-load_scores(stage).keys(),key=lambda q:(len(q),q))
        print(stage,len(pending),flush=True)
        for i in range(0,len(pending),24):
            batch=pending[i:i+24]
            captured=[]
            h=model.classifier.register_forward_hook(lambda m,args,y:captured.append(args[0].clone()))
            try:
                pred=model.batch_classify_text(batch,{gl.TASK:list(gl.LABELS)},batch_size=8,include_confidence=True)
            finally:
                h.remove()
            z,t=probs(torch.stack(captured))
            for p,r in zip(z,pred,strict=True):
                assert abs(max(p,1-p)-r[gl.TASK]['confidence'])<1e-5
            path=OUT/stage/(hashlib.sha256(repr(batch).encode()).hexdigest()+'.json')
            write(path,dict(zip(batch,zip(z,t),strict=True)))
            n=len(qs)-len(pending)+i+len(batch)
            write(OUT/'scores.json',dict(phase=stage,completed=n,total=len(qs),progress_at=time.time()))
            if i%240==0:
                print(stage,n,len(qs),flush=True)
        assert qs<=load_scores(stage).keys()
        write(OUT/(stage+'-done.json'),dict(queries=len(qs),head=sha(HEAD),adapter=sha(OUT/'adapter.pt') if stage=='lora' else None))

if __name__=='__main__':
    main()
