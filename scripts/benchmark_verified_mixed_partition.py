#!/usr/bin/env python3
"""Mixed graph: independent region + affine feedback + two finite clock roots.
Two 100M-tick scenarios, exact full state and all component observations.
Hand reference is deliberately specialized to the fixed region inputs.
"""
import json,statistics,subprocess,sys,tempfile
from pathlib import Path
from benchmark_verified_multi_control import CPP as CLOCKS_CPP,decode as decode_clocks
from benchmark_verified_joint_feedback import ROOT,timed
from glyph.compilation import CompilationPipeline
from glyph.verified_dependency_graph import prepare_graph,run_graph
from glyph.verified_mixed_partition import MixedSession

SOURCE=ROOT/'examples/verified_mixed_partition.glyph'
CONFIG=ROOT/'examples/verified_mixed_partition_scenarios.json'
# Existing independent clock reference plus a separate optimized C++ tick
# loop for the two closed components. All components execute in ONE process.
CPP=CLOCKS_CPP[:CLOCKS_CPP.index('int main(')]+r'''
struct Extra {
 unsigned mode=0,total=0,phase=0,lr=1; // Idle, Work, Pause, Done
 std::array<Counter,4> m;
 std::array<std::array<int64_t,2>,2> q{{{{-1,-1}},{{-1,-1}}}};
 void region() {
  if(mode==0){mode=1;total=phase=0;}
  else if(mode==1&&total>=50000000){mode=3;}
  else if(mode==1&&phase>=5){mode=2;phase=0;}
  else if(mode==1){++total;++phase;}
  else if(mode==2&&phase>=3){mode=1;phase=0;}
  else if(mode==2){++phase;}
 }
 void joint(bool inject,bool mix) {
   unsigned parity=(lr^(lr>>1))&1;
   lr=(parity^inject)|((parity^mix)<<1);
 }
 void sample_joint(U t) {
   for(unsigned j=0;j<2;++j){auto &v=q[j][(lr>>j&1)?0:1];if(v<0)v=t;}
 }
 void print() {std::cout<<mode<<" "<<total<<" "<<phase<<" "<<lr<<" ";for(auto&v:m)v.print();for(auto&v:q)std::cout<<v[0]<<" "<<v[1]<<" ";std::cout<<"\n";}
};
void extra(int sc,bool hand) {
 Extra e;e.m[0].add(0);e.sample_joint(0);
 if(!hand) {
   for(U t=0;t<N;++t){e.region();e.joint(sc&&t>=1003,false);e.m[e.mode].add(t+1);e.sample_joint(t+1);}
 } else {
   // Closed-form result for fixed enable/start, no reset:
   // 9,999,999 full Work(6)/Pause(4) cycles, then Work(6),
   // then Done starting at 99,999,997.
   const U done=1+(50000000/5-1)*10+6;
   e.m[1].add(1,6*(50000000/5));
   e.m[2].add(7,4*(50000000/5-1));
   e.m[3].add(done,N-done+1);
   e.mode=3;e.total=50000000;e.phase=5;
   U cursor=0;
   auto span=[&](U end,bool inject) {
     // Four possible packed joint states, exact first-occurrence cycle.
     std::array<int64_t,4> seen{{-1,-1,-1,-1}};U t=cursor;
     while(t<end) {
       if(seen[e.lr]>=0) {
         U per=t-U(seen[e.lr]);U skip=(end-t)/per;
         if(skip){t+=skip*per;continue;}
       } else seen[e.lr]=t;
       e.joint(inject,false);e.sample_joint(++t);
     }
     cursor=end;
   };
   if(sc){span(1003,false);span(N,true);}else span(N,false);
 }
 e.print();
}
int main(int argc,char**argv){bool hand=argc==2&&std::string(argv[1])=="hand";for(int sc=0;sc<2;++sc){run(sc,hand);extra(sc,hand);}}
'''
def decode(lines):
 out=[]
 for i in range(0,len(lines),2):
  state,obs=decode_clocks(lines[i]);t=iter(map(int,lines[i+1].split()))
  mode,total,phase,lr=(next(t) for _ in range(4));modes=('Idle','Work','Pause','Done')
  state['region']={'mode':modes[mode],'total':total,'phase':phase}
  def v():n=next(t);return n if n>=0 else None
  h={m:(next(t),v()) for m in modes}
  obs['region']={'counts':{m:x[0] for m,x in h.items()},'first_tick':{m:x[1] for m,x in h.items()}}
  for j,k in enumerate(('left','right')):
   state[k]={'flag':bool(lr>>j&1)};obs[k]={'queries':{'active':{'first_hit':v(),'first_miss':v()}}}
  assert next(t,None) is None
  out.append((state,obs))
 return out

def main():
 cfg=json.loads(CONFIG.read_text());src=SOURCE.read_text()
 with tempfile.TemporaryDirectory() as d:
  p=Path(d);cpp=p/'ref.cpp';exe=p/'ref';cpp.write_text(CPP)
  b,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cpp),'-o',str(exe)],capture_output=True,check=True))
  prep,g=timed(lambda:prepare_graph(CompilationPipeline().compile_text(src).model,'step',cfg['components']))
  assert g.backend=='mixed-partition'
  times={k:[] for k in ('cpp_tick','cpp_hand','glyph_prepared','glyph_session','glyph_cli')};want=None
  with MixedSession(g.plan) as session:
   for j in range(5):
    for k,args in [('cpp_tick',[]),('cpp_hand',['hand'])]:
     ms,r=timed(lambda:subprocess.run([str(exe),*args],capture_output=True,text=True,check=True,timeout=120));got=decode(r.stdout.splitlines())
     if want is None:want=got
     else:assert got==want,(k,got,want)
     times[k].append(ms)
    for k,fn in [('glyph_prepared',lambda:run_graph(g,cfg)),('glyph_session',lambda:session.run({**cfg,'format':'glyph.verified-mixed-partition.scenarios.v1'}))]:
     ms,r=timed(fn);assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want,(k,r)
     times[k].append(ms)
    out=p/f'out-{j}.json';ms,_=timed(lambda:subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(SOURCE),str(CONFIG),'--function','step','--output',str(out)],cwd=ROOT,capture_output=True,check=True))
    r=json.loads(out.read_text());assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want;times['glyph_cli'].append(ms)
 med={k:statistics.median(v) for k,v in times.items()}
 print(json.dumps({'exact':True,'workload':'2 x 100M; finite roots 2+3 period, 63-bit driven data, numeric region, two-bit coupled feedback, shared external leaf routing; 17 observations/full state',
                   'cpp_compile_ms':b,'glyph_prepare_ms':prep,'raw_ms':times,'median_ms':med,
                   'speedup_vs_tick':{k:med['cpp_tick']/med[k] for k in ('glyph_prepared','glyph_session','glyph_cli')},
                   'speedup_vs_hand':med['cpp_hand']/med['glyph_session']},indent=2))
if __name__=='__main__':main()
