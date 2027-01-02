#!/usr/bin/env python3
"""Raw feedback SCC of 128 state bits reduces by exact wire alias cancellation."""
import json,statistics,subprocess,sys,tempfile
from pathlib import Path
from benchmark_verified_joint_feedback import ROOT,timed
from glyph.compilation import CompilationPipeline
from glyph.verified_joint_affine import prepare_semantic,run_partitioned
SOURCE=ROOT/'examples/verified_semantic_cancelled_graph.glyph';CONFIG=ROOT/'examples/verified_semantic_cancelled_graph_scenarios.json'
CPP=r'''
#include <array>
#include <bit>
#include <cstdint>
#include <iostream>
#include <string>
using U=uint64_t;constexpr U N=100000000,C=1ULL<<32,MASK=C-1;
U step(U z,bool inj){z&=MASK;return C|(z>>1)|(((z^(z>>16)^U(inj))&1)<<31);}
using Mat=std::array<U,33>;
U linear(const Mat&m,U z){U r=0;while(z){unsigned j=std::countr_zero(z);r^=m[j];z&=z-1;}return r;}
U jump(U z,U n,bool inj){Mat m{};U off=step(C,inj);for(unsigned j=0;j<32;++j)m[j]=step(C|(1ULL<<j),inj)^off;m[32]=off;
 while(n){if(n&1)z=linear(m,z);n>>=1;if(n){Mat t;for(unsigned j=0;j<33;++j)t[j]=linear(m,m[j]);m=t;}}return z;}
struct Obs{std::array<std::array<int64_t,2>,2> q{{{{-1,-1}},{{-1,-1}}}};
 void sample(U z,U t){bool h[2]={bool(z&1),((z^(z>>31))&1)==0};for(int j=0;j<2;++j)if(q[j][h[j]?0:1]<0)q[j][h[j]?0:1]=t;}
 void print(U z){std::cout<<(z&MASK)<<" ";for(auto&x:q)std::cout<<x[0]<<" "<<x[1]<<" ";std::cout<<"\n";}
};
void run(int sc,bool fast){std::array<U,4> z;std::array<Obs,4> o;for(unsigned i=0;i<4;++i){z[i]=C|(1ULL<<i);o[i].sample(z[i],0);}
 U cursor=0;bool e0=false,e1=true;
 auto span=[&](U end){U n=end-cursor,k=fast?std::min<U>(n,33):n;for(unsigned lane=0;lane<4;++lane){
    bool inj=lane%2?e1:e0;for(U j=1;j<=k;++j){z[lane]=step(z[lane],inj);o[lane].sample(z[lane],cursor+j);}if(fast)z[lane]=jump(z[lane],n-k,inj);
 }cursor=end;};
 if(sc){span(1003);e0=true;e1=false;span(50000003);e1=true;span(N);}else span(N);
 for(unsigned i=0;i<4;++i)o[i].print(z[i]);
 }
int main(int argc,char**argv){bool fast=argc==2&&std::string(argv[1])=="hand";for(int s=0;s<2;++s)run(s,fast);}
'''
def decode(raw):
 lines=raw.splitlines();assert len(lines)==8;result=[]
 for b in (0,4):
  state={};obs={}
  for i in range(4):
   z,h,m,ph,pm=map(int,lines[b+i].split())
   def maybe(x):return None if x<0 else x
   state[f'd{i}']={f'a{k}':bool(z>>k&1) for k in range(32)}
   obs[f'd{i}']={'queries':{'head':{'first_hit':maybe(h),'first_miss':maybe(m)},'parity':{'first_hit':maybe(ph),'first_miss':maybe(pm)}}}
  result.append((state,obs))
 return result
def main():
 cfg=json.loads(CONFIG.read_text());src=SOURCE.read_text()
 with tempfile.TemporaryDirectory() as d:
  root=Path(d);cpp=root/'tick.cpp';exe=root/'tick';cpp.write_text(CPP)
  b,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cpp),'-o',str(exe)],capture_output=True,check=True))
  prep,plan=timed(lambda:prepare_semantic(CompilationPipeline().compile_text(src).model,'step',cfg['components']))
  times={k:[] for k in ('cpp_tick','cpp_hand','glyph_session','glyph_cli')};want=None
  for i in range(3):
   for key,args in [('cpp_tick',[]),('cpp_hand',['hand'])]:
    ms,r=timed(lambda:subprocess.run([str(exe),*args],capture_output=True,text=True,check=True));got=decode(r.stdout)
    if want is None:want=got
    else:assert got==want
    times[key].append(ms)
   ms,r=timed(lambda:run_partitioned(plan,cfg));assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want;times['glyph_session'].append(ms)
   out=root/f'out-{i}.json';ms,_=timed(lambda:subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(SOURCE),str(CONFIG),'--function','step','--output',str(out)],cwd=ROOT,capture_output=True,check=True));r=json.loads(out.read_text())
   assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want;times['glyph_cli'].append(ms)
  med={k:statistics.median(v) for k,v in times.items()}
  print(json.dumps({'exact':True,'raw_scc_state_bits':128,'semantic_blocks':[len(x.affine.state.fields) for x in plan.blocks],
   'workload':'2 scenarios x100M ticks; 8 parity observations; cross-lane old-state alias terms cancel','cpp_compile_ms':b,'glyph_prepare_ms':prep,'raw_ms':times,'median_ms':med,'speedup_vs_tick':{k:med['cpp_tick']/med[k] for k in ('glyph_session','glyph_cli')},'speedup_vs_hand':med['cpp_hand']/med['glyph_session']},indent=2))
if __name__=='__main__':main()
