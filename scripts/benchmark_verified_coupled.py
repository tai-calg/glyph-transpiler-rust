#!/usr/bin/env python3
"""Coupled finite controller -> affine data: independent tick and hand event algebra.
Both C++ baselines return all observations and final fields of the fixed
examples. Hand algorithm specifically exploits the known alternating
controller and constant affine recurrence; it is not generic Glyph.
"""
import json,statistics,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_coupled import prepare_coupled,run_coupled
SOURCE=ROOT/'examples/verified_coupled_periodic.glyph'
CONFIG=ROOT/'examples/verified_coupled_periodic_scenarios.json'
CPP=r'''
#include <array>
#include <bit>
#include <cstdint>
#include <iostream>
#include <string>
using U=uint64_t;
constexpr U N=100000000,MASK=(1ULL<<31)-1,C=1ULL<<63;
struct Count{U n=0;int64_t first=-1;void add(U at,U num=1){if(num){n+=num;if(first<0)first=at;}}void print(){std::cout<<n<<" "<<first<<" ";}};
struct Obs{
 std::array<Count,3> phase;std::array<Count,2> gate;Count active;
 std::array<std::array<int64_t,2>,3> q{{{{-1,-1}},{{-1,-1}},{{-1,-1}}}};
 void ctrl(unsigned ph,bool g,U at,U num=1){phase[ph].add(at,num);gate[g].add(at,num);if(ph==1&&g)active.add(at,num);}
 void data(U z,U t){
   U a=z&MASK,b=(z>>31)&MASK;bool flag=(z>>62)&1;
   bool h[3]={((a^b)&1)==0,!flag,bool((a^(a>>30)^b)&1)};
   for(int j=0;j<3;++j)if(q[j][h[j]]<0)q[j][h[j]]=t;
 }
 void print(unsigned ph,bool g,U z){
   std::cout<<ph<<" "<<g<<" "<<(z&MASK)<<" "<<((z>>31)&MASK)<<" "<<((z>>62)&1)<<" ";
   for(auto& x:phase)x.print();for(auto& x:gate)x.print();active.print();
   for(auto& x:q)std::cout<<x[1]<<" "<<x[0]<<" ";std::cout<<"\n";
 }
};
U advance(U z,bool inj){
 U a=z&MASK,b=(z>>31)&MASK,f=(z>>62)&1;
 f^=(a^b)&1;a=(a>>1)|(((a^(a>>15)^U(inj))&1)<<30);
 b=(b>>1)|(((b^(b>>15)^U(inj))&1)<<30);
 return C|a|(b<<31)|(f<<62);
}
using Mat=std::array<U,64>;
U linear(const Mat& m,U z){U ans=0;while(z){unsigned j=std::countr_zero(z);ans^=m[j];z&=z-1;}return ans;}
U power(U z,U n,bool inj){
 Mat m{};U off=advance(C,inj);
 for(unsigned j=0;j<63;++j)m[j]=advance(C|(1ULL<<j),inj)^off;m[63]=off;
 while(n){if(n&1)z=linear(m,z);n>>=1;if(n){Mat out;for(unsigned j=0;j<64;++j)out[j]=linear(m,m[j]);m=out;}}
 return z;
}
void tick(int sc){
 unsigned ph=0;bool g=false;U z=C|1|(1ULL<<31);Obs o;
 for(U t=0;t<=N;++t){
   o.ctrl(ph,g,t);o.data(z,t);if(t==N)break;
   bool inj=sc&&t>=1003,hold=sc&&t>=50000003;
   if(g)z=advance(z,inj);
   if(!hold){ph=(ph==0||ph==2)?1:2;g=ph==1;}
 }
 o.print(ph,g,z);
}
void hand(int sc){
 unsigned ph=0;bool g=false;U z=C|1|(1ULL<<31),cursor=0;Obs o;o.ctrl(ph,g,0);o.data(z,0);
 auto span=[&](U end,bool inj,bool hold){
   U n=end-cursor;if(!n)return;
   U first=0,stride=1,count=0; // first enabled pre-state offset
   if(hold){o.ctrl(ph,g,cursor+1,n);count=g?n:0;}
   else{
     // Post-states alternate Run/Wait. Boot's first post-state is Run.
     unsigned next=(ph==0||ph==2)?1:2;
     U a=(n+1)/2,b=n/2;
     o.ctrl(next,next==1,cursor+1,a);
     o.ctrl(next==1?2:1,next!=1,cursor+2,b);
     first=g?0:1;stride=2;count=n>first?1+(n-1-first)/2:0;
     ph=n%2?next:(next==1?2:1);g=ph==1;
   }
   // For a fixed affine recurrence in 64 homogeneous dimensions, a
   // Boolean parity indicator absent for 64 consecutive effective
   // states remains absent by linear dependence. Map effective update
   // index to actual completion tick; disabled ticks preserve state.
   U k=std::min<U>(count,64);
   for(U j=0;j<k;++j){z=advance(z,inj);o.data(z,cursor+first+1+j*stride);}
   z=power(z,count-k,inj);cursor=end;
 };
 if(sc){span(1003,false,false);span(50000003,true,false);span(N,true,true);}
 else span(N,false,false);
 o.print(ph,g,z);
}
int main(int argc,char** argv){bool fast=argc==2&&std::string(argv[1])=="hand";for(int s=0;s<2;++s)if(fast)hand(s);else tick(s);}
'''
def decode(line):
    t=iter(map(int,line.split()));ph,g,a,b,flag=(next(t) for _ in range(5))
    phases=['Boot','Run','Wait'];state={'control':{'phase':phases[ph],'gate':bool(g)},'data':{**{f'a{i}':bool(a>>i&1) for i in range(31)},**{f'b{i}':bool(b>>i&1) for i in range(31)},'flag':bool(flag)}}
    def pair():
        n,f=next(t),next(t);return {'count':n,'first_tick':f if f>=0 else None}
    cnt=[[pair() for _ in range(3)],[pair() for _ in range(2)]];q=pair()
    def read():
        x=next(t);return x if x>=0 else None
    data={k:{'first_hit':read(),'first_miss':read()} for k in ('equal_head','flag_zero','mixed')}
    assert next(t,None) is None
    return state,{'control':{'counts':[[x['count'] for x in row] for row in cnt],'first_tick':[[x['first_tick'] for x in row] for row in cnt],'queries':{'active':q}},'data':{'queries':data}}
def timed(fn):t=time.perf_counter();r=fn();return (time.perf_counter()-t)*1000,r
def main():
    cfg=json.loads(CONFIG.read_text());src=SOURCE.read_text()
    with tempfile.TemporaryDirectory() as d:
        p=Path(d);cpp=p/'ref.cpp';exe=p/'ref';cpp.write_text(CPP)
        build,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cpp),'-o',str(exe)],capture_output=True,check=True))
        prep,plan=timed(lambda:prepare_coupled(CompilationPipeline().compile_text(src).model,'step',cfg['components']))
        timings={k:[] for k in ('cpp_tick','cpp_hand','glyph_session','glyph_cli')};expected=None
        for i in range(5):
            for k,args in [('cpp_tick',[]),('cpp_hand',['hand'])]:
                ms,r=timed(lambda:subprocess.run([str(exe),*args],capture_output=True,text=True,check=True));out=list(map(decode,r.stdout.splitlines()))
                if expected is None:expected=out
                else:assert out==expected,(k,out,expected)
                timings[k].append(ms)
            ms,r=timed(lambda:run_coupled(plan,cfg));assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==expected;timings['glyph_session'].append(ms)
            file=p/f'cli-{i}.json';ms,_=timed(lambda:subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(SOURCE),str(CONFIG),'--function','step','--output',str(file)],cwd=ROOT,capture_output=True,check=True))
            r=json.loads(file.read_text());assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==expected;timings['glyph_cli'].append(ms)
        med={k:statistics.median(v) for k,v in timings.items()}
        print(json.dumps({'exact':True,'workload':'two 100M ticks finite old-state controller + 63-bit affine data; 9 observation families; fixed two sparse scenarios','cpp_compile_ms':build,'glyph_prepare_ms':prep,'raw_ms':timings,'median_ms':med,'speedup_vs_cpp_tick':{k:med['cpp_tick']/med[k] for k in ('glyph_session','glyph_cli')},'speedup_vs_cpp_hand':med['cpp_hand']/med['glyph_session'],'cold_inprocess_vs_cpp_compile':(build+timings['cpp_tick'][0])/(prep+timings['glyph_session'][0])},indent=2))
if __name__=='__main__':main()
