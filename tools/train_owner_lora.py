"""LoRA для верхних блоков энкодера GLiNER Decide. Только пары из train."""
import sys, os, time, random, math
from pathlib import Path
from collections import Counter
from itertools import combinations
from gliner_owner_v3 import MODEL, ROOT, rows, views, pair, owner_ids, gl, read, write
from evaluate_random_linker import key
from diverse_benchmark import sha

OUT=ROOT/'data/experiments/owner-lora-v1'
OUT.mkdir(exist_ok=True,parents=True)
HEAD=OUT.parent/'gliner-owner-v3/full/head.pt'
SEED=161226
os.environ['HF_HUB_OFFLINE']='1'
sys.path.insert(0,str(MODEL/'lib'))
import torch
from torch import nn

class LowRank(nn.Module):
    def __init__(self, base, rank=8):
        super().__init__()
        self.base=base
        self.a=nn.Linear(base.in_features,rank,bias=False)
        self.b=nn.Linear(rank,base.out_features,bias=False)
        nn.init.zeros_(self.b.weight)

    def forward(self,x):
        return self.base(x)+2*self.b(self.a(x))


def examples(records=None, quote=2):
    counts=Counter()
    for r in rows('train') if records is None else records:
        assert r['split']=='train'
        ids={key(e):set(owner_ids(e['person_id'])) for e in r['gold']['entities']}
        for a,c in combinations(views(r),2):
            x,y=ids[key(a[0])],ids[key(c[0])]
            if x and y:
                counts[pair(a,c,quote),int(x.isdisjoint(y))]+=1
    return counts


def forward(model,texts):
    schema=model._classification_schema({gl.TASK:list(gl.LABELS)})
    batch=model.processor.collate_fn_inference([(s,schema.build()) for s in texts],
                  architecture=model.architecture)
    encoded=model.encode_tokens(batch,None)
    _,items=model.processor.extract_embeddings_from_batch(encoded,batch.input_ids,batch)
    x=torch.stack([torch.stack([e for e in item[0][1:]]) for item in items])
    return model.classifier(x).squeeze(-1)


def save(path,obj):
    tmp=path.with_suffix('.tmp')
    torch.save(obj,tmp)
    tmp.replace(path)


def main(*, output=OUT, head=HEAD, snapshot=None, quote=2, epochs=1):
    from gliner2 import AutoExtractor
    torch.manual_seed(SEED)
    torch.set_num_threads(5)
    output.mkdir(exist_ok=True,parents=True)
    counts=examples(read(snapshot)['records'] if snapshot else None,quote)
    totals=[sum(n for (q,t),n in counts.items() if t==label) for label in (0,1)]
    items=sorted(counts,key=lambda item:(len(item[0]),item))
    batches=[items[i:i+8] for i in range(0,len(items),8)]
    rng=random.Random(SEED)
    original_batches=batches
    batches=[]
    for _ in range(epochs):
        epoch=original_batches.copy()
        rng.shuffle(epoch)
        batches.extend(epoch)
    print('train',totals,len(items),len(batches),flush=True)
    model=AutoExtractor.from_pretrained(str(MODEL/'model'),map_location='cpu',local_files_only=True).eval()
    if head is not None:
        model.classifier.load_state_dict(torch.load(head,map_location='cpu',weights_only=True))
    model.requires_grad_(False)
    layers={}
    for name,m in list(model.named_modules()):
        if name.startswith('encoder.encoder.layer.') and int(name.split('.')[3])>=8 and name.endswith(('query_proj','value_proj')):
            parent,attr=name.rsplit('.',1)
            layers[name]=LowRank(m)
            setattr(model.get_submodule(parent),attr,layers[name])
    assert len(layers)==8
    params=[p for p in model.parameters() if p.requires_grad]
    check=[q for q,t in batches[0]]
    original=model.batch_classify_text(check,{gl.TASK:list(gl.LABELS)},include_confidence=True)
    logits=forward(model,check)
    for p,r in zip(logits.detach().softmax(-1),original,strict=True):
        assert abs(p.max().item()-r[gl.TASK]['confidence'])<1e-4
        assert gl.LABELS[p.argmax().item()]==r[gl.TASK]['label']
    print('parity OK',logits.shape,logits.requires_grad,sum(p.numel() for p in params),flush=True)
    optimizer=torch.optim.AdamW(params,lr=0.0003)
    ck=output/'train-state.pt'
    identity=dict(head=sha(head) if head else 'native',train=sha(snapshot or ROOT/'data/releases/session-diverse-3600-v2/train/targets/snapshot.json'),
                  seed=SEED,rank=8,scale=2,epochs=epochs,classes=totals,queries=len(items),layers=list(layers))
    if snapshot or quote!=2:
        identity.update(quote=quote,base=sha(MODEL/'model/model.safetensors'))
    start=0
    if ck.exists():
        state=torch.load(ck,map_location='cpu',weights_only=True)
        assert state['identity']==identity
        for name,w in state['lora'].items():
            layers[name].a.weight.data.copy_(w[0])
            layers[name].b.weight.data.copy_(w[1])
        optimizer.load_state_dict(state['optimizer'])
        start=state['step']
    losses=[]
    for index,batch in enumerate(batches[start:],start+1):
        optimizer.zero_grad(set_to_none=True)
        scores=forward(model,[q for q,t in batch])
        w=torch.tensor([counts[q,t]/totals[t] for q,t in batch])
        target=torch.tensor([t for q,t in batch])
        loss=(nn.functional.cross_entropy(scores,target,reduction='none')*w).sum()*len(batches)/2
        loss.backward()
        norm=nn.utils.clip_grad_norm_(params,1.,error_if_nonfinite=True)
        if index==1:
            assert norm>0
        optimizer.step()
        losses.append(float(loss.detach()))
        if index%10==0 or index==len(batches) or index==1:
            weights={name:(m.a.weight.detach(),m.b.weight.detach()) for name,m in layers.items()}
            save(ck,dict(identity=identity,step=index,optimizer=optimizer.state_dict(),lora=weights))
            write(output/'training.json',dict(phase='train',completed=index,total=len(batches),
                  progress_at=time.time(),loss=sum(losses[-10:])/len(losses[-10:])))
            print(index,len(batches),round(losses[-1],4),flush=True)
    state=torch.load(ck,map_location='cpu',weights_only=True)
    assert all(w[1].abs().sum()>0 for w in state['lora'].values())
    save(output/'adapter.pt',dict(identity=identity,lora=state['lora']))
    print('adapter ready',flush=True)

if __name__=='__main__':
    main()
