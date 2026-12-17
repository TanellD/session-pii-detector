"""HTTP-замер на loopback. Своя сессия для каждого диалога, одна реплика за раз."""
import argparse
import asyncio
from collections import Counter
import importlib.util
import multiprocessing as mp
import os
from pathlib import Path
import sys
import json
import time
import socket
from uuid import uuid4

from stress_linker_v2 import ROOT, DEST, MODEL, NER, RT, stats, read


def serve(sock, threads):
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', TOKENIZERS_PARALLELISM='false',
                      PII_TORCH_THREADS=str(threads), OMP_NUM_THREADS=str(threads),
                      MKL_NUM_THREADS=str(threads), PII_LINKER_MODE='stub',
                      PII_PROFILE_BUNDLE=str(DEST/'bundle'), PII_GLINER25_DIR=str(MODEL/'model'))
    import torch
    import uvicorn
    torch.set_num_threads(threads)
    torch.set_num_interop_threads(1)
    from session_pii.detectors import build_detectors, DetectorSettings
    from session_pii.normalization import resolve
    from session_pii.models import Candidate
    contract = importlib.util.spec_from_file_location('tools.annotation_contract', ROOT/'tools/annotation_contract.py')
    validator = importlib.util.module_from_spec(contract)
    sys.modules[contract.name] = validator
    contract.loader.exec_module(validator)
    # Рантайм детектора и HTTP-сервис используют разные версии схемы спана.
    spec = importlib.util.spec_from_file_location('checkpoint_api', ROOT/'src/session_pii/__init__.py')
    api = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = api
    spec.loader.exec_module(api)
    api.__path__.append(str(ROOT/'tools/checkpoint_runtime'))
    from checkpoint_api.app import create_app
    from checkpoint_api.profile_decide import configured_linker
    from checkpoint_api.components import DetectionResult
    from checkpoint_api.models import Span
    detector, empty = build_detectors(DetectorSettings(mode='gliner',model_dir=NER,adapter_revision='v2'))
    detector.initialize()
    linker, evaluator = configured_linker()

    class Adapter:
        def detect(self, msg):
            d = detector.detect(msg)
            contacts = [s for s in d.spans if s.type in ('email','phone')]
            spans = {(s.start,s.end,s.type):Candidate(**s.model_dump(),sources=('ner',))
                     for s in d.spans if s.type!='address' or not any(
                     c.start<=s.start and s.end<=c.end for c in contacts)}
            kept,_ = resolve(tuple(spans[k] for k in sorted(spans)))
            return DetectionResult(tuple(Span(type=s.type,start=s.start,end=s.end,score=s.score)
                                         for s in kept), d.complete, d.reasons)

    app = create_app(ner=Adapter(), regexp=empty, linker=linker, evaluator=evaluator)
    from checkpoint_api.models import Message, Verdict
    app.state.service.pipeline.process(Message(message_id=1,text=read(DEST/'stress-input.json')[0][0]),(),Verdict())
    uvicorn.Server(uvicorn.Config(app,access_log=False,log_level='warning')).run(sockets=[sock])


def peak(times, window):
    if not times or times[-1]<window:
        return None
    left = high = 0
    for right, end in enumerate(times):
        while times[left] <= end-window:
            left += 1
        high = max(high,right-left+1)
    return high/window


async def run(args):
    import httpx
    ctx=mp.get_context('spawn')
    workers, sockets, clients=[],[],[]
    docs=read(DEST/'stress-input.json')
    output=DEST/('http-'+args.label+'.json')
    report=dict(workers=args.workers,threads=args.threads,repeat=args.repeat,runs={})
    try:
        for i in range(args.workers):
            sock=socket.socket()
            sock.bind(('127.0.0.1',0))
            sockets.append(sock)
            p=ctx.Process(target=serve,args=(sock,args.threads))
            p.start()
            workers.append(p)
            clients.append(httpx.AsyncClient(base_url='http://127.0.0.1:'+str(sock.getsockname()[1]),
                                             trust_env=False,timeout=120))
        async def ready(client,p):
            for _ in range(480):
                if not p.is_alive():
                    raise RuntimeError('worker exited')
                try:
                    if (await client.get('/healthz',timeout=1)).status_code==200:
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(1)
            raise TimeoutError('server startup')
        await asyncio.gather(*(ready(c,p) for c,p in zip(clients,workers)))
        print('ready',flush=True)

        async def session(client,messages,records,start):
            sid=uuid4().hex
            res=await client.post('/v1/sessions',json=dict(session_id=sid))
            epoch=res.raise_for_status().json()['session_epoch']
            for i,text in enumerate(messages,1):
                payload=dict(session_id=sid,session_epoch=epoch,expected_state_version=i-1,
                             message=dict(message_id=i,text=text))
                begin=time.perf_counter()
                try:
                    r=await client.post('/v1/analyze',json=payload)
                    end=time.perf_counter()
                    code=str(r.status_code)
                    if code=='200':
                        data=r.json()
                        if data['state_version']!=i or not data['verdict']['coverage_complete']:
                            code='incomplete'
                except httpx.HTTPError as exc:
                    end=time.perf_counter()
                    code=type(exc).__name__
                records.append((begin-start,end-start,code))
                if code!='200':
                    return

        async def warm(c):
            records=[]
            await session(c,docs[0],records,time.perf_counter())
            assert len(records)==len(docs[0]) and all(r[2]=='200' for r in records),records
        await asyncio.gather(*(warm(c) for c in clients))
        print('warm',flush=True)
        for limit in args.clients:
            records=[]
            pending=iter(sorted(docs*args.repeat,key=len,reverse=True))
            async def load(c):
                for messages in pending:
                    await session(c,messages,records,start)
            start=time.perf_counter()
            await asyncio.gather(*(load(clients[i%args.workers]) for i in range(limit)))
            elapsed=time.perf_counter()-start
            good=sorted(b for a,b,code in records if code=='200')
            inflight=maximum=0
            for _,delta in sorted([(a,1) for a,b,c in records]+[(b,-1) for a,b,c in records]):
                inflight+=delta
                maximum=max(inflight,maximum)
            result=dict(requests=len(records),planned=sum(map(len,docs))*args.repeat,
                        codes=Counter(x[2] for x in records),wall=elapsed,concurrency=maximum,
                        rps=len(good)/elapsed,peak1=peak(good,1),peak10=peak(good,10),
                        ms=stats([(b-a)*1000 for a,b,c in records if c=='200']))
            cg=Path('/sys/fs/cgroup')
            if (cg/'memory.peak').is_file():
                result['container_peak_bytes']=int((cg/'memory.peak').read_text())
                result['memory_events']=dict(line.split() for line in (cg/'memory.events').read_text().splitlines())
            print(limit,result,flush=True)
            report['runs'][limit]=dict(**result,events=records)
            output.write_text(json.dumps(report,indent=2),encoding='utf8')
    finally:
        for c in clients:
            await c.aclose()
        for p in workers:
            if p.is_alive():
                p.terminate()
            p.join(10)
            if p.is_alive():
                p.kill()
                p.join()
        for sock in sockets:
            sock.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--workers',type=int,default=1)
    parser.add_argument('--threads',type=int,default=2)
    parser.add_argument('--clients',type=int,nargs='+',default=[8])
    parser.add_argument('--repeat',type=int,default=1)
    parser.add_argument('--label',default='local')
    asyncio.run(run(parser.parse_args()))
