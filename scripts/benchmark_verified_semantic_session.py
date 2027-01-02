#!/usr/bin/env python3
"""Proof reuse and single native process for all semantically closed blocks."""
import json,statistics,subprocess,tempfile
from pathlib import Path
from benchmark_verified_semantic_graph import CPP,decode,timed,ROOT,SOURCE,CONFIG
from glyph.compilation import CompilationPipeline
from glyph.verified_joint_affine import prepare_semantic,PartitionedSession
def main():
 cfg=json.loads(CONFIG.read_text());src=SOURCE.read_text()
 with tempfile.TemporaryDirectory() as d:
  p=Path(d);cpp=p/'ref.cpp';exe=p/'ref';cpp.write_text(CPP)
  build,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cpp),'-o',str(exe)],capture_output=True,check=True))
  prep,plan=timed(lambda:prepare_semantic(CompilationPipeline().compile_text(src).model,'step',cfg['components']))
  times={k:[] for k in ('cpp_tick','cpp_hand','glyph_reference','glyph_native_multi')};want=None;native_metrics=[]
  with PartitionedSession(plan) as ref,PartitionedSession(plan,executor='native') as native:
   for _ in range(5):
    for k,args in [('cpp_tick',[]),('cpp_hand',['hand'])]:
     ms,r=timed(lambda:subprocess.run([str(exe),*args],capture_output=True,text=True,check=True));got=decode(r.stdout)
     if want is None:want=got
     else:assert got==want
     times[k].append(ms)
    for k,session in [('glyph_reference',ref),('glyph_native_multi',native)]:
     ms,r=timed(lambda:session.run(cfg));assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want
     times[k].append(ms)
     if k=='glyph_native_multi':
      assert r['native_process_count']==1;native_metrics.append({'payload_bytes':r['packed_input_bytes'],'native_wall_ms':r['native_execution_ms']})
   built=native.build_ms
 med={k:statistics.median(v) for k,v in times.items()}
 print(json.dumps({'exact':True,'workload':'128-bit raw SCC cancellation to 4x32, two 100M-tick scenarios, 8 parity observations','cpp_compile_ms':build,'glyph_prepare_ms':prep,'native_multi_build_ms':built,'raw_ms':times,'median_ms':med,'native_metrics':native_metrics,
  'speedup_vs_tick':{k:med['cpp_tick']/med[k] for k in ('glyph_reference','glyph_native_multi')},'speedup_vs_hand':{k:med['cpp_hand']/med[k] for k in ('glyph_reference','glyph_native_multi')}},indent=2))
if __name__=='__main__':main()
