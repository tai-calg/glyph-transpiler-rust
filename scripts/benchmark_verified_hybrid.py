#!/usr/bin/env python3
"""End-to-end CLI timing of composed verifier vs independent packed C++ tick model.
Fixed examples only; C++ implementation deliberately does not use the certified
child implementations or their generated native source.
"""
import json,subprocess,sys,tempfile,time,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'examples/verified_hybrid_system.glyph'
CONFIG=ROOT/'examples/verified_hybrid_scenarios.json'
CPP=r'''
#include <array>
#include <cstdint>
#include <iostream>
using U=uint64_t;
constexpr U N=100000000, MASK=(1ULL<<31)-1;
struct Counter {
 U n=0; int64_t first=-1;
 void add(U tick){++n;if(first<0)first=tick;}
 void print(){std::cout<<n<<" "<<first<<" ";}
};
int main(){
 for(int scenario=0;scenario<2;++scenario){
  unsigned mode=0,total=0,phase=0,finite=0;bool latched=false,flag=false;
  U a=1,b=1;
  std::array<Counter,4> rc;Counter rq;std::array<Counter,3> fc;std::array<Counter,2> lc;Counter fq;
  std::array<std::array<int64_t,2>,3> af{{{{-1,-1}},{{-1,-1}},{{-1,-1}}}};
  for(U t=0;t<=N;++t){
    rc[mode].add(t);if(mode==1&&total>=100)rq.add(t);
    fc[finite].add(t);lc[latched].add(t);if(finite==2&&latched)fq.add(t);
    bool q[3]={((a^b)&1)==0,!flag,bool((a^(a>>30)^b)&1)};
    for(int j=0;j<3;++j)if(af[j][q[j]]<0)af[j][q[j]]=t;
    if(t==N)break;
    bool event=scenario&&t>=1000;
    if(event){mode=0;total=phase=0;}else{
      if(mode==0){mode=1;total=phase=0;}
      else if(mode==1&&total>=50000000)mode=3;
      else if(mode==1&&phase>=5){mode=2;phase=0;}
      else if(mode==1&&total<50000000&&phase<5){++total;++phase;}
      else if(mode==2&&phase>=3){mode=1;phase=0;}
      else if(mode==2&&phase<3)++phase;
    }
    flag^=bool((a^b)&1);a=(a>>1)|(((a^(a>>15)^U(event))&1)<<30);
    b=(b>>1)|(((b^(b>>15)^U(event))&1)<<30);
    if(event){finite=0;latched=false;}
    else if(finite==0){finite=1;latched=true;}
    else if(finite==1)finite=2;
  }
  std::cout<<mode<<" "<<total<<" "<<phase<<" "<<a<<" "<<b<<" "<<flag<<" "<<finite<<" "<<latched<<" ";
  for(auto& x:rc)x.print();rq.print();for(auto& x:fc)x.print();for(auto& x:lc)x.print();fq.print();
  for(auto& q:af)std::cout<<q[1]<<" "<<q[0]<<" ";std::cout<<"\n";
 }
}
'''
def expected(line):
    v=iter(map(int,line.split()));mode,total,phase,a,b,flag,fin,latch=(next(v) for _ in range(8))
    modes=['Idle','Work','Pause','Done'];ph=['Off','On','Hold']
    state={'region':{'mode':modes[mode],'total':total,'phase':phase},'affine':{**{f'a{i}':bool(a>>i&1) for i in range(31)},**{f'b{i}':bool(b>>i&1) for i in range(31)},'flag':bool(flag)},'finite':{'phase':ph[fin],'latched':bool(latch)}}
    def count():
        n,t=next(v),next(v);return {'count':n,'first_tick':None if t<0 else t}
    rc=[count() for _ in modes];rq=count();fc=[[count() for _ in ph],[count() for _ in (0,1)]];fq=count()
    def maybe(x):return None if x<0 else x
    aq={k:{'first_hit':maybe(next(v)),'first_miss':maybe(next(v))} for k in ('equal_head','flag_zero','mixed')}
    assert next(v,None) is None
    return state,{'region':{'counts':dict(zip(modes,(x['count'] for x in rc))),'first_tick':dict(zip(modes,(x['first_tick'] for x in rc))),'queries':{'work_total':rq}},'finite':{'counts':[[x['count'] for x in row] for row in fc],'first_tick':[[x['first_tick'] for x in row] for row in fc],'queries':{'held_latched':fq}},'affine':{'queries':aq}}
def main():
    with tempfile.TemporaryDirectory() as d:
        p=Path(d);cpp=p/'tick.cpp';exe=p/'tick';cpp.write_text(CPP);cache=p/'cache';cache.mkdir(mode=0o700)
        def run(cmd):t=time.perf_counter();r=subprocess.run(cmd,capture_output=True,text=True,check=True,timeout=180,cwd=ROOT);return (time.perf_counter()-t)*1000,r.stdout
        build,_=run(['g++','-std=c++20','-O3',str(cpp),'-o',str(exe)])
        tick=[];gl=[];results=[]
        for i in range(5):
            elapsed,raw=run([str(exe)]);tick.append(elapsed);want=list(map(expected,raw.splitlines()))
            out=p/f'out-{i}.json';elapsed,_=run([sys.executable,'-m','glyph.verified_sim_cli',str(SOURCE),str(CONFIG),'--function','step','--output',str(out),'--cache-dir',str(cache)])
            obj=json.loads(out.read_text());assert obj['all_pass'] and [(s['last_state'],s['observations']) for s in obj['scenarios']]==want
            gl.append(elapsed);results.append({k:obj[k] for k in ('prepare_ms','build_ms','native_execution_ms','native_process_count')})
        out={'workload':'2 scenarios * 100M, exact final state and all 14 observation families', 'comparison':'independent packed C++ -O3 tick (not optimal closed-form algorithm)', 'exact':True,
             'cpp_build_ms':build,'cpp_process_ms':tick,'glyph_full_cli_ms':gl,'glyph_details':results,
             'warm_median_speedup':statistics.median(tick[1:])/statistics.median(gl[1:]),'cold_including_cpp_build_speedup':(build+tick[0])/gl[0]}
        print(json.dumps(out,indent=2))
if __name__=='__main__':main()
