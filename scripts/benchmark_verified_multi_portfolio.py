#!/usr/bin/env python3
"""Held-out event densities for the empirical auto cost policy.
Compare cold total cost (includes native build) and reused sessions.
"""
import json,statistics,subprocess,tempfile
from pathlib import Path
from benchmark_verified_multi_dense import CPP,config,values,decode,SOURCE,CONFIG
from benchmark_verified_joint_feedback import timed
from glyph.compilation import CompilationPipeline
from glyph.verified_multi_control import prepare_multi,MultiAutoSession

def main():
 spec=json.loads(CONFIG.read_text())['components'];prep,p=timed(lambda:prepare_multi(CompilationPipeline().compile_text(SOURCE.read_text()).model,'step',spec))
 with tempfile.TemporaryDirectory() as d:
  q=Path(d);src=q/'ref.cpp';src.write_text(CPP);exe=q/'sim'
  cb,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(src),'-o',str(exe)],check=True,capture_output=True))
  rows=[]
  with MultiAutoSession(p,executor='reference') as r,MultiAutoSession(p,executor='native-tick') as n,MultiAutoSession(p) as auto:
   for ticks,period in ((120000,8),(150000,7500),(200000,500),(1000000,10000),(240000,6)):
    cfg=config(ticks,period);cpp_ms,cp=timed(lambda:subprocess.run([str(exe),str(ticks),str(period)],check=True,capture_output=True,text=True));want=decode(cp.stdout)
    cold={}
    for key,mode in [('periodic','reference'),('native','native-tick'),('auto','auto')]:
     with MultiAutoSession(p,executor=mode) as s:
      ms,result=timed(lambda:s.run(cfg));assert values(result)==want
      cold[key]={'wall_ms':ms,'executor':result['selected_executor'],'build_ms':result['build_ms'],'estimate':result.get('cost_estimate')}
    warm={k:[] for k in ('periodic','native','auto')}
    for rep in range(2):
     for key,s in [('periodic',r),('native',n),('auto',auto)]:
      ms,result=timed(lambda:s.run(cfg));assert values(result)==want
      warm[key].append({'wall_ms':ms,'executor':result['selected_executor'],'build_ms':result['build_ms'],'estimate':result.get('cost_estimate')})
    rows.append({'ticks':ticks,'events':len(cfg['scenarios'][0]['events']),'cpp_tick_ms':cpp_ms,'cold':cold,'warm':warm})
 print(json.dumps({'exact':True,'source_prepare_ms':prep,'cpp_compile_ms':cb,'results':rows},indent=2))
if __name__=='__main__':main()
