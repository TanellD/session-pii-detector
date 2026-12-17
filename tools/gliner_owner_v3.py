"""Сравнение GLiNER Decide на эталонных упоминаниях. Внешние API не используются."""
import os, sys, random, itertools, time, hashlib
from collections import Counter, defaultdict
from types import SimpleNamespace
from diverse_benchmark import ROOT, MODEL, read, write
from session_pii import gliner25_linker as gl
from evaluate_random_linker import owner_ids

BASE = ROOT/'data/experiments/gliner-owner-v3'
BASE.mkdir(exist_ok=True,parents=True)
DATA = ROOT/'data/releases'
SRC = {k: DATA/'session-diverse-3600-v2'/k for k in ['train','validation','test']}
SRC.update(long=DATA/'session-workshops-192-v2/test', free=DATA/'free-dialogues-v1/test')
SEED=151226
NAMES={'first_name','last_name','patronymic','person'}


def rows(split):
    items=read(SRC[split]/'targets/snapshot.json')['records']
    random.Random(SEED).shuffle(items)
    return items


def views(row):
    doc=row['gold']
    groups=defaultdict(list)
    for e in doc['entities']:
        groups[e['message_id']].append({k:e[k] for k in ('message_id','type','start','end')})
    previous=''
    out=[]
    for m in doc['messages']:
        text=m['text']
        spans=sorted(groups[m['id']],key=lambda e:e['start'])
        objs=[SimpleNamespace(**e) for e in spans]
        masked=list(gl.masked_sentences(text,objs))
        named=list(gl.masked_sentences(text,[SimpleNamespace(start=e.start,end=e.end,
            type=text[e.start:e.end] if e.type in NAMES else e.type) for e in objs]))
        for e,a,c in zip(spans,masked,named,strict=True):
            out.append((e,a,c,previous,text,spans))
        for e in reversed(spans):
            if e['type'] not in NAMES:
                text=text[:e['start']]+e['type']+text[e['end']:]
        previous=text
    return out


def pair(a,c,kind):
    return f'1. {a[kind]}\n2. {c[kind]}'


def prepare():
    os.environ['HF_HUB_OFFLINE']='1'
    sys.path.insert(0,str(MODEL/'lib'))
    import torch
    from gliner2 import AutoExtractor
    torch.set_num_threads(5)
    torch.manual_seed(SEED)
    model=AutoExtractor.from_pretrained(str(MODEL/'model'),map_location='cpu',local_files_only=True).eval()
    model.requires_grad_(False)
    torch.save(model.classifier,BASE/'original.pt')
    start=time.monotonic()
    for split,n,path,batch in batches():
        if path.exists():
            continue
        captured=[]
        handle=model.classifier.register_forward_hook(lambda m,args,y: captured.append(args[0].detach().clone()))
        try:
            with torch.no_grad():
                out=model.batch_classify_text(batch,{gl.TASK:list(gl.LABELS)},batch_size=8,include_confidence=True)
        finally:
            handle.remove()
        x=torch.stack(captured)
        probs=model.classifier(x).squeeze(-1).softmax(-1)
        for p,res in zip(probs,out,strict=True):
            assert abs(p.max().item()-res[gl.TASK]['confidence'])<1e-5
            assert gl.LABELS[p.argmax().item()]==res[gl.TASK]['label']
        temp=path.with_suffix('.tmp')
        torch.save((batch,x),temp)
        temp.replace(path)
        print(split,n,path.stem[:8],round(time.monotonic()-start,1),flush=True)

def batches():
    seen=set()
    for split,n in [('free',24),('validation',96),('train',192),('test',96),('long',48),
                    ('validation',720),('test',720),('long',192),('train',2160)]:
        pending=set()
        for r in rows(split)[:n]:
            for a,c in itertools.combinations(views(r),2):
                pending.add(pair(a,c,2))
                if split!='train':
                    pending.add(pair(a,c,1))
        texts=sorted(pending-seen,key=lambda q:(len(q),q))
        seen.update(texts)
        for offset in range(0,len(texts),32):
            batch=texts[offset:offset+32]
            path=BASE/(hashlib.sha256(repr(batch).encode()).hexdigest()+'.pt')
            yield split,n,path,batch


if __name__=='__main__':
    prepare()
