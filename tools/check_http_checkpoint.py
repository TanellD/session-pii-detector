"""Независимый пересчёт RPS из времён завершения запросов к /v1/analyze."""
import argparse
from bisect import bisect_right
from pathlib import Path
import json
from collections import Counter
from math import ceil, isclose

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--label', default='local')
    args = parser.parse_args()
    source = Path('data/experiments/final-linker-v2') / f'http-{args.label}.json'
    data = json.loads(source.read_text(encoding='utf8'))
    if args.label == 'runpod32':
        assert data['workers']==4 and data['repeat']==6 and data['threads']==2
        assert set(data['runs'])=={'4','8','16','32'}
    for limit, r in data['runs'].items():
        assert len(r['events'])==r['requests']
        assert Counter(code for _,_,code in r['events'])==r['codes']
        starts=sorted(a for a,_,_ in r['events'])
        stops=sorted(b for _,b,_ in r['events'])
        concurrency=max(i+1-bisect_right(stops,t) for i,t in enumerate(starts))
        assert concurrency==r['concurrency']<=int(limit)
        good = [(a,b) for a,b,code in r['events'] if code=='200']
        ends = sorted(b for a,b in good)
        durations = sorted((b-a)*1000 for a,b in good)
        assert all(0<=a<=b<=r['wall'] for a,b in good)
        assert len(good)==r['codes']['200']
        assert isclose(r['rps'],len(good)/r['wall'])
        for window in (1,10):
            if ends[-1] < window:
                continue
            peak = max((i+1-bisect_right(ends,t-window))/window for i,t in enumerate(ends))
            assert isclose(peak,r[f'peak{window}'])
        for quantile in (50,95,99,100):
            name='maximum' if quantile==100 else f'p{quantile}'
            assert isclose(durations[ceil(quantile*len(good)/100)-1],r['ms'][name])
        print(limit, {k:v for k,v in r.items() if k!='events'})
