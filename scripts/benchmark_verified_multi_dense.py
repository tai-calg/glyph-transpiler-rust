#!/usr/bin/env python3
"""Density crossover and exact native fallback, distinct changing inputs.

Native and periodic paths consume the identical nested scenario. C++ tick
generates the same deterministic held-input pattern in-process (favorable
to C++: no input serialization). Independent comparisons include every root
state/observation and data parity. Times include Python scenario validation,
packet encoding and native subprocess, not the input generator or plan build.
"""
import copy,json,statistics,subprocess,sys,tempfile
from pathlib import Path
from benchmark_verified_multi_control import CPP as CLOCKS_CPP,decode
from benchmark_verified_joint_feedback import ROOT,timed
from glyph.compilation import CompilationPipeline
from glyph.verified_multi_control import prepare_multi,MultiAutoSession
SOURCE=ROOT/'examples/verified_multi_control.glyph'
CONFIG=ROOT/'examples/verified_multi_control_scenarios.json'
CPP=CLOCKS_CPP[:CLOCKS_CPP.index('int main(')]+r'''
void dense(U ticks,U interval) {
 unsigned a=0,b=0;U z=C|1;bool reset=false,hold=false,inject=false,mix=false;Obs o;o.ctrl(a,b,0);o.data(z,0);
 for(U t=0;t<ticks;++t){
  if(t%interval==0){U j=t/interval;reset=j%17==0;hold=j%7==0;inject=j&1;mix=(j>>1)&1;}
  z=step(z,a==1,inject^mix^(b==1));
  if(reset){a=b=0;}else if(!hold){a=(a+1)%2;b=(b+1)%3;}
  o.ctrl(a,b,t+1);o.data(z,t+1);
 }
 o.print(a,b,z);
}
int main(int argc,char**argv){if(argc!=3)return 1;dense(std::stoull(argv[1]),std::stoull(argv[2]));}
'''
def config(n,period):
 c=json.loads(CONFIG.read_text());s=c['scenarios'][0];s['ticks']=n;s['events']=[]
 s['assertions']={k:[] for k in c['components']}
 for t in range(0,n,period):
  j=t//period
  s['events'].append({'tick':t,'set':{'control':{'reset':j%17==0,'hold':j%7==0},'ext':{'inject':bool(j&1),'mix':bool(j>>1&1)}}})
 c['scenarios']=[s];return c

def values(r):return r['scenarios'][0]['last_state'],r['scenarios'][0]['observations']
def main():
 src=SOURCE.read_text();spec=json.loads(CONFIG.read_text())['components']
 prep,p=timed(lambda:prepare_multi(CompilationPipeline().compile_text(src).model,'step',spec))
 with tempfile.TemporaryDirectory() as d:
  q=Path(d);cpp=q/'ref.cpp';cpp.write_text(CPP);exe=q/'ref'
  cb,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cpp),'-o',str(exe)],check=True,capture_output=True))
  results=[]
  with MultiAutoSession(p,executor='reference') as ref,MultiAutoSession(p,executor='native-tick') as native,MultiAutoSession(p) as auto:
   for n,period in ((100000,10000),(100000,1000),(100000,100),(100000,10),(100000,1),(1000000,10)):
    c=config(n,period);times={k:[] for k in ('cpp_tick','periodic','native_tick','auto')};build=[];packet=0;chosen=[]
    # First native call includes build; record it separately and exclude from warm medians.
    for k in range(3):
     ms,r=timed(lambda:subprocess.run([str(exe),str(n),str(period)],check=True,capture_output=True,text=True));want=decode(r.stdout);times['cpp_tick'].append(ms)
     ms,r=timed(lambda:ref.run(c));assert values(r)==want;times['periodic'].append(ms)
     ms,r=timed(lambda:native.run(c));assert values(r)==want;times['native_tick'].append(ms-r['build_ms']);build.append(r['build_ms']);packet=r['packet_bytes']
     ms,r=timed(lambda:auto.run(c));assert values(r)==want;times['auto'].append(ms-r['build_ms']);chosen.append({'executor':r['selected_executor'],'build_ms':r['build_ms']})
    med={k:statistics.median(v) for k,v in times.items()}
    results.append({'ticks':n,'events':len(c['scenarios'][0]['events']),'input_json_bytes':len(json.dumps(c).encode()),'native_packet_bytes':packet,'raw_ms':times,'median_ms':med,'native_build_ms':build,'auto':chosen,'native_vs_periodic':med['periodic']/med['native_tick'],'native_vs_cpp':med['cpp_tick']/med['native_tick']})
    print(f'finished {n}/{period}',file=sys.stderr,flush=True)
 print(json.dumps({'exact':True,'source_prepare_ms':prep,'cpp_compile_ms':cb,'results':results},indent=2))
if __name__=='__main__':main()
