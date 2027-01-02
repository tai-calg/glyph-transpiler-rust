#!/usr/bin/env python3
"""Persistent same-source affine feedback proof/native session comparison."""
import json,statistics,subprocess,tempfile
from pathlib import Path
from benchmark_verified_joint_feedback import CPP,decode,timed,ROOT,SOURCE,CONFIG
from glyph.compilation import CompilationPipeline
from glyph.verified_joint_affine import prepare_joint,JointSession
def main():
 cfg=json.loads(CONFIG.read_text());src=SOURCE.read_text()
 with tempfile.TemporaryDirectory() as d:
  p=Path(d);cpp=p/'tick.cpp';exe=p/'tick';cpp.write_text(CPP)
  build,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cpp),'-o',str(exe)],capture_output=True,check=True))
  prep,plan=timed(lambda:prepare_joint(CompilationPipeline().compile_text(src).model,'step',cfg['components']))
  timings={k:[] for k in ('cpp_tick','cpp_hand','glyph_reference','glyph_native')};want=None
  with JointSession(plan) as ref,JointSession(plan,executor='native') as native:
   for _ in range(5):
    for key,args in [('cpp_tick',[]),('cpp_hand',['hand'])]:
     ms,r=timed(lambda:subprocess.run([str(exe),*args],capture_output=True,text=True,check=True));got=list(map(decode,r.stdout.splitlines()))
     if want is None:want=got
     else:assert got==want
     timings[key].append(ms)
    for key,session in [('glyph_reference',ref),('glyph_native',native)]:
     ms,r=timed(lambda:session.run(cfg));assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want
     timings[key].append(ms)
   b=native.build_ms
  med={k:statistics.median(v) for k,v in timings.items()}
  print(json.dumps({'exact':True,'workload':'two 100M ticks, 62-bit feedback state and 4 parity observations','cpp_compile_ms':build,'glyph_prepare_ms':prep,'glyph_native_build_ms':b,'raw_ms':timings,'median_ms':med,
   'speedup_vs_cpp_tick':{k:med['cpp_tick']/med[k] for k in ('glyph_reference','glyph_native')},'speedup_vs_cpp_hand':{k:med['cpp_hand']/med[k] for k in ('glyph_reference','glyph_native')}},indent=2))
if __name__=='__main__':main()
