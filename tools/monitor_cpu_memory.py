"""Опрос cgroup v2 каждую секунду для матрицы нагрузочного теста Runpod."""
from pathlib import Path
import json,time
cg=Path('/sys/fs/cgroup')
def read(name):
 return int((cg/name).read_text())
for _ in range(2800):
 p=Path('data/experiments/final-linker-v2/cpu-runpod.json')
 try:
  done=list(json.loads(p.read_text())['runs']) if p.exists() else []
 except ValueError: continue
 a=dict(x.split() for x in (cg/'memory.stat').read_text().splitlines())
 print(len(done),read('memory.current'),a['anon'],read('memory.peak'),flush=True)
 if len(done)==4:break
 time.sleep(1)
