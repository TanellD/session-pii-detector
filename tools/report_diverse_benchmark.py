"""Пересчёт метрик на сохранённых предсказаниях."""
from collections import Counter
import math
import statistics
from diverse_benchmark import read, write
from calibrate_cached_risk import measured
from evaluate_gemma_linker import matched_linker_metrics
from evaluate_random_linker import extraction, key
from session_pii.risk import RiskPolicy
from tune_runtime_risk import replay_actual

def metrics(rows,values):
    gold=[dict(expected=r['expected_first_alert'],uncertain=r['final_uncertain']) for r in rows]
    m=measured(gold,values)
    m['sessions']=len(rows)
    m['fp0_numerator']=sum(r['expected'] is None and not r['uncertain'] and p is not None
                           for r,p in zip(gold,values,strict=True))
    off=m.pop('offsets')
    abs_off=sorted(map(abs,off))
    m['offset']=dict(n=len(off),histogram=dict(sorted(Counter(off).items())),
                     early=sum(v<0 for v in off),late=sum(v>0 for v in off),exact=off.count(0),
                     early_rate=sum(v<0 for v in off)/len(off) if off else None,
                     late_rate=sum(v>0 for v in off)/len(off) if off else None,
                     median_abs=statistics.median(abs_off) if off else None,
                     p95_abs=abs_off[math.ceil(.95*len(off))-1] if off else None,
                     max_abs=max(abs_off,default=None))
    assert m['timely']['fp']==m['session']['fp']+m['offset']['early']
    assert m['timely']['fn']==m['session']['fn']+m['offset']['late']
    return m
