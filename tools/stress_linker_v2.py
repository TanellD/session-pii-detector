"""Прогретый CPU-конвейер. Независимые сессии, один процесс на реплику."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json, math, multiprocessing as mp, os, platform, statistics, sys, time

ROOT=Path(__file__).resolve().parents[1]
RT=ROOT/'outputs/pr63-gliner25-zero'
EXP=ROOT/'data/experiments'
DEST=EXP/'final-linker-v2'
MODEL=EXP/'gliner25-ownership-2026-12-14'
NER=ROOT/'outputs/session-adapter-integration/outputs/gliner-prepared'
sys.path[:0]=[str(MODEL/'lib'),str(RT/'src'),str(RT),str(ROOT)]


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def stats(values):
    x=sorted(values)
    if not x:
        return {}
    return dict(n=len(x),mean=statistics.mean(x),p50=x[math.ceil(.50*len(x))-1],
                p95=x[math.ceil(.95*len(x))-1],p99=x[math.ceil(.99*len(x))-1],maximum=x[-1])


def peak():
    if sys.platform!='win32':
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024
    import ctypes
    data=(ctypes.c_uint64*10)()
    if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1),ctypes.byref(data),ctypes.sizeof(data)):
        return data[1]/2**20


def worker(index,n,clients,threads,barrier,queue,method):
    try:
        run(index,n,clients,threads,barrier,queue,method)
    except BaseException as err:
        barrier.abort()
        queue.put(dict(failed=type(err).__name__))
        raise


def run(index,n,clients,threads,barrier,queue,method):
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TOKENIZERS_PARALLELISM='false',
                      PII_TORCH_THREADS=str(threads),OMP_NUM_THREADS=str(threads),MKL_NUM_THREADS=str(threads))
    start=time.perf_counter()
    import torch
    torch.set_num_threads(threads)
    torch.set_num_interop_threads(1)
    import session_pii
    session_pii.__path__.append(str(ROOT/'tools/checkpoint_runtime'))
    from session_pii.detectors import build_detectors,DetectorSettings
    from session_pii.pipeline import Pipeline
    from session_pii.models import Message,Verdict
    from session_pii.components import DetectionResult,LinkResult
    from session_pii.observability import context
    from session_pii.profile_decide import DecideProfile,scorer,merge_adapter,ProfileLinker
    from session_pii.risk import RiskEvaluator,RiskPolicy
    config=read(DEST/'selection.json')['candidates'][method]['config']
    evaluator=RiskEvaluator(RiskPolicy.model_validate(config['policy']))
    profile=ProfileLinker(read(EXP/'russian-v2/profile.json'))
    base,empty=build_detectors(DetectorSettings(mode='gliner',model_dir=NER,adapter_revision='v2'))
    base.initialize()
    if method!='profile':
        from gliner2 import AutoExtractor
        net=AutoExtractor.from_pretrained(str(MODEL/'model'),map_location='cpu',local_files_only=True).eval()
        if method.startswith(('lora','head')):
            net.classifier.load_state_dict(torch.load(EXP/'gliner-owner-v3/full/head.pt',map_location='cpu',weights_only=True))
        if method.startswith('lora'):
            merge_adapter(net,torch.load(EXP/'owner-lora-v1/adapter.pt',map_location='cpu',weights_only=True))
        score=scorer(net)
        if method.endswith('_profile'):
            linker=DecideProfile(profile,score,config['cut'],config['margin'])
        elif method in ('lora','named','head'):
            from tools.bench_owner_lora import MaxScore
            linker=MaxScore(score,config['cut'])
        else:
            raise ValueError(method)

    class Detector:
        def detect(self,msg):
            d=base.detect(msg)
            contacts=[s for s in d.spans if s.type in ('email','phone')]
            spans=tuple(s for s in d.spans if s.type!='address' or not any(
                c.start<=s.start and s.end<=c.end for c in contacts))
            return DetectionResult(spans,d.complete,d.reasons)

    class Session:
        def __init__(self):
            self.state=profile.session() if method=='profile' else None

        def link(self,msg,candidates,facts):
            if method=='profile':
                hints=self.state.step(msg.text,[dict(type=s.type,start=s.start,end=s.end,
                                                     message_id=msg.message_id) for s in candidates])
                return LinkResult(tuple(h['person_id'] for h in hints),
                                  service_contacts=tuple(h['service_contact'] for h in hints))
            result,self.state=linker.advance(msg,candidates,self.state)
            return result if isinstance(result,LinkResult) else LinkResult(tuple(result))

    def process(messages):
        pipe=Pipeline(Detector(),empty,Session(),evaluator)
        facts,verdict=(),Verdict()
        rec=[]
        for i,text in enumerate(messages,1):
            state=dict(stages_ms={},request_id=None)
            token=context.set(state)
            try:
                begin=time.perf_counter()
                step=pipe.process(Message(message_id=i,text=text),facts,verdict)
                facts,verdict=step.facts,step.verdict
                verdict.model_dump(mode='json')
                ms=(time.perf_counter()-begin)*1000
                rec.append((ms,len(step.entities),state['stages_ms']['ner'],state['stages_ms']['linker'],
                            verdict.coverage_complete))
            finally:
                context.reset(token)
        return rec

    docs=read(DEST/'stress-input.json')
    process(docs[0])
    startup=time.perf_counter()-start
    with ThreadPoolExecutor(max_workers=clients) as pool:
        barrier.wait(timeout=480)
        begin=time.perf_counter()
        cpu=time.process_time()
        rows=list(pool.map(process,docs[index::n]))
        end=time.perf_counter()
        cpu=time.process_time()-cpu
    queue.put(dict(start=begin,end=end,cpu=cpu,peak_mib=peak(),startup=startup,
                   records=[x for row in rows for x in row]))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--label',required=True)
    parser.add_argument('--matrix',default='1x1,1x4,2x2,4x1')
    parser.add_argument('--threads',type=int,default=2)
    parser.add_argument('--method')
    args=parser.parse_args()
    if not (DEST/'stress-input.json').exists():
        src=ROOT/'data/releases/session-diverse-3600-v2'
        assert read(src/'manifest.json')['synthetic_only']
        rows=read(src/'validation/inputs/sessions.json')[:12]
        docs=[[m['text'] for m in r['messages']] for r in rows]
        (DEST/'stress-input.json').write_text(json.dumps(docs,ensure_ascii=False),encoding='utf8')
    method=args.method or read(DEST/'selection.json')['selected']
    ctx=mp.get_context('spawn')
    result=dict(method=method,cpu=platform.processor(),os=platform.platform(),threads=args.threads,
                logical=os.cpu_count(),runs={})
    if Path('/proc/cpuinfo').exists():
        result['cpu']=next(x for x in Path('/proc/cpuinfo').read_text().splitlines() if 'model name' in x)
    for mode in args.matrix.split(','):
        n,c=map(int,mode.split('x'))
        barrier=ctx.Barrier(n)
        queue=ctx.Queue()
        processes=[ctx.Process(target=worker,args=(i,n,c,args.threads,barrier,queue,method)) for i in range(n)]
        for p in processes:
            p.start()
        workers=[queue.get(timeout=1200) for p in processes]
        for p in processes:
            p.join()
        assert all(p.exitcode==0 for p in processes), 'failed worker'
        rec=[x for w in workers for x in w['records']]
        elapsed=max(w['end'] for w in workers)-min(w['start'] for w in workers)
        assert len(rec)==sum(map(len,read(DEST/'stress-input.json')))
        r=dict(requests=len(rec),wall=elapsed,rps=len(rec)/elapsed,cpu_cores=sum(w['cpu'] for w in workers)/elapsed,
               startup=max(w['startup'] for w in workers),peak_sum_mib=sum(w['peak_mib'] for w in workers),
               incomplete=sum(not x[4] for x in rec),all_ms=stats([x[0] for x in rec]),
               nonempty_ms=stats([x[0] for x in rec if x[1]]),ner_ms=stats([x[2] for x in rec]),
               linker_ms=stats([x[3] for x in rec if x[1]]))
        result['runs'][mode]=r
        print(mode,round(r['rps'],2),r['all_ms'],r['incomplete'],flush=True)
        (DEST/('cpu-'+args.label+'.json')).write_text(json.dumps(result,indent=2),encoding='utf8')


if __name__=='__main__':
    main()
