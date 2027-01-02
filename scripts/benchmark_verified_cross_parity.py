#!/usr/bin/env python3
"""Global parity query across four exactly independent 32-bit affine blocks."""
import json,statistics,subprocess,tempfile
from pathlib import Path
from benchmark_verified_semantic_graph import CPP as BASE,ROOT,timed
from glyph.compilation import CompilationPipeline
from glyph.verified_joint_affine import prepare_semantic,PartitionedSession
SOURCE=ROOT/'examples/verified_cross_parity.glyph';CONFIG=ROOT/'examples/verified_cross_parity_scenarios.json'
CPP=BASE[:BASE.index('void run(')]+r'''
void run(int sc,bool fast){std::array<U,4> z;std::array<Obs,4> o;std::array<bool,4> inj{};std::array<int64_t,2> cross{{-1,-1}};
 for(unsigned i=0;i<4;++i)z[i]=C|1;
 auto sample=[&](U t){U parity=0;for(unsigned i=0;i<4;++i){o[i].sample(z[i],t);parity^=z[i];}
  unsigned k=(parity&1)?0:1;if(cross[k]<0)cross[k]=t;};
 sample(0);U cursor=0;
 auto span=[&](U end){U n=end-cursor,k=fast?std::min<U>(n,132):n;
  for(U j=1;j<=k;++j){for(unsigned i=0;i<4;++i)z[i]=step(z[i],inj[i]);sample(cursor+j);}
  if(fast)for(unsigned i=0;i<4;++i)z[i]=jump(z[i],n-k,inj[i]);cursor=end;};
 if(sc){span(1003);inj[1]=true;span(50000003);inj[3]=true;span(N);}else span(N);
 for(unsigned i=0;i<4;++i)o[i].print(z[i]);std::cout<<cross[0]<<" "<<cross[1]<<"\n";
}
int main(int argc,char**argv){bool fast=argc==2&&std::string(argv[1])=="hand";for(int s=0;s<2;++s)run(s,fast);}
'''
def decode(raw):
 lines=raw.splitlines();assert len(lines)==10;out=[]
 def m(x):return None if x<0 else x
 for b in (0,5):
  state={};queries={}
  for i in range(4):
   z,h,miss,p,pm=map(int,lines[b+i].split());state.update({f'b{i}_{j}':bool(z>>j&1) for j in range(32)})
   queries[f'head{i}']={'first_hit':m(h),'first_miss':m(miss)};queries[f'parity{i}']={'first_hit':m(p),'first_miss':m(pm)}
  a,c=map(int,lines[b+4].split());queries['cross']={'first_hit':m(a),'first_miss':m(c)}
  out.append(({'block':state},{'block':{'queries':queries}}))
 return out
def main():
 cfg=json.loads(CONFIG.read_text());src=SOURCE.read_text()
 with tempfile.TemporaryDirectory() as d:
  p=Path(d);cpp=p/'ref.cpp';exe=p/'ref';cpp.write_text(CPP)
  b,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cpp),'-o',str(exe)],capture_output=True,check=True))
  prep,plan=timed(lambda:prepare_semantic(CompilationPipeline().compile_text(src).model,'step',cfg['components']));assert len(plan.cross_queries)==1
  times={k:[] for k in ('cpp_tick','cpp_hand','glyph_reference','glyph_native_multi')};want=None;diag=[]
  with PartitionedSession(plan) as ref,PartitionedSession(plan,executor='native') as native:
   for _ in range(3):
    for k,args in [('cpp_tick',[]),('cpp_hand',['hand'])]:
     ms,r=timed(lambda:subprocess.run([str(exe),*args],capture_output=True,text=True,check=True));got=decode(r.stdout)
     if want is None:want=got
     else:assert got==want
     times[k].append(ms)
    for k,sess in [('glyph_reference',ref),('glyph_native_multi',native)]:
     ms,r=timed(lambda:sess.run(cfg));assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want;times[k].append(ms)
     diag.append({'executor':k,'cross_observation_ms':r['cross_observation_ms'],'diagnostics':[s['cross_diagnostic'] for s in r['scenarios']]})
   gb=native.build_ms
  med={k:statistics.median(v) for k,v in times.items()}
  print(json.dumps({'exact':True,'workload':'128 state bits, 4 exact blocks, 1 across-block parity; 2x100M steps','cpp_compile_ms':b,'glyph_prepare_ms':prep,'glyph_native_build_ms':gb,'raw_ms':times,'median_ms':med,
   'speedup_vs_tick':{k:med['cpp_tick']/med[k] for k in ('glyph_reference','glyph_native_multi')},'speedup_vs_hand':{k:med['cpp_hand']/med[k] for k in ('glyph_reference','glyph_native_multi')},'cross_diagnostics':diag},indent=2))
if __name__=='__main__':main()
