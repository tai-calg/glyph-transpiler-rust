#!/usr/bin/env python3
"""Two mutually coupled 31-bit lanes, independent C++ tick and hand matrix jumps."""
import json,statistics,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from glyph.compilation import CompilationPipeline
from glyph.verified_joint_affine import prepare_joint,run_joint
SOURCE=ROOT/'examples/verified_joint_feedback.glyph';CONFIG=ROOT/'examples/verified_joint_feedback_scenarios.json'
CPP=r'''
#include <array>
#include <bit>
#include <cstdint>
#include <iostream>
#include <string>
using U=uint64_t;constexpr U N=100000000, MASK=(1ULL<<31)-1,C=1ULL<<62;
struct Input{bool lr,le,li,rr,re,ri;};
U step(U z,Input x){U a=z&MASK,b=(z>>31)&MASK;
 U aa=x.lr?0:x.le?((a>>1)|(((a^(a>>15)^b^U(x.li))&1)<<30)):a;
 U bb=x.rr?0:x.re?((b>>1)|(((b^(b>>15)^a^U(x.ri))&1)<<30)):b;
 return C|aa|(bb<<31);}
using Mat=std::array<U,63>;
U linear(const Mat& m,U z){U out=0;while(z){auto j=std::countr_zero(z);out^=m[j];z&=z-1;}return out;}
U jump(U z,U n,Input x){Mat m{};U off=step(C,x);for(unsigned j=0;j<62;++j)m[j]=step(C|(1ULL<<j),x)^off;m[62]=off;
 while(n){if(n&1)z=linear(m,z);n>>=1;if(n){Mat t;for(unsigned j=0;j<63;++j)t[j]=linear(m,m[j]);m=t;}}return z;}
struct Obs{
 std::array<std::array<int64_t,2>,4> q{{{{-1,-1}},{{-1,-1}},{{-1,-1}},{{-1,-1}}}};
 void sample(U z,U t){U a=z&MASK,b=(z>>31)&MASK;
 bool h[4]={bool(a&1),((a^(a>>30))&1)==0,bool(b&1),((b^(b>>30))&1)==0};
 for(int j=0;j<4;++j)if(q[j][h[j]?0:1]<0)q[j][h[j]?0:1]=t;}
 void print(U z){std::cout<<(z&MASK)<<" "<<((z>>31)&MASK)<<" ";for(auto& x:q)std::cout<<x[0]<<" "<<x[1]<<" ";std::cout<<"\n";}
};
void run(int sc,bool fast){U z=C|1|(1ULL<<34),cursor=0;Obs o;o.sample(z,0);Input u{false,true,false,false,true,false};
 auto span=[&](U end){U n=end-cursor,k=fast?std::min<U>(n,63):n;for(U j=1;j<=k;++j){z=step(z,u);o.sample(z,cursor+j);}if(fast)z=jump(z,n-k,u);cursor=end;};
 if(sc){span(1003);u.li=true;span(50000003);u.re=false;span(N);}
 else span(N);o.print(z);
}
int main(int argc,char** argv){bool fast=argc==2&&std::string(argv[1])=="hand";for(int s=0;s<2;++s)run(s,fast);}
'''
def timed(fn):t=time.perf_counter();r=fn();return (time.perf_counter()-t)*1000,r
def decode(line):
    vals=iter(map(int,line.split()));a,b=next(vals),next(vals)
    state={top:{f'a{i}':bool(v>>i&1) for i in range(31)} for top,v in [('left',a),('right',b)]}
    def read():x=next(vals);return x if x>=0 else None
    observations={top:{'queries':{q:{'first_hit':read(),'first_miss':read()} for q in ('head','parity')}} for top in ('left','right')}
    assert next(vals,None) is None
    return state,observations
def main():
    cfg=json.loads(CONFIG.read_text());src=SOURCE.read_text()
    with tempfile.TemporaryDirectory() as d:
        p=Path(d);cpp=p/'ref.cpp';exe=p/'ref';cpp.write_text(CPP)
        b,_=timed(lambda:subprocess.run(['g++','-std=c++20','-O3',str(cpp),'-o',str(exe)],capture_output=True,check=True))
        prep,plan=timed(lambda:prepare_joint(CompilationPipeline().compile_text(src).model,'step',cfg['components']))
        times={k:[] for k in ('cpp_tick','cpp_hand','glyph_session','glyph_cli','glyph_native_cached')};want=None;native=[]
        cache=p/'cache';cache.mkdir(mode=0o700)
        for j in range(3):
            for k,args in [('cpp_tick',[]),('cpp_hand',['hand'])]:
                ms,r=timed(lambda:subprocess.run([str(exe),*args],capture_output=True,text=True,check=True,timeout=120));got=list(map(decode,r.stdout.splitlines()))
                if want is None:want=got
                else:assert got==want
                times[k].append(ms)
            ms,r=timed(lambda:run_joint(plan,cfg));assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want;times['glyph_session'].append(ms)
            ms,r=timed(lambda:run_joint(plan,cfg,executor='native',cache_dir=cache));assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want;times['glyph_native_cached'].append(ms);native.append({'build_ms':r['build_ms'],'execution_ms':r['native_execution_ms'],'cache_hit':r['native_cache_hit']})
            out=p/f'out-{j}.json';ms,_=timed(lambda:subprocess.run([sys.executable,'-m','glyph.verified_sim_cli',str(SOURCE),str(CONFIG),'--function','step','--output',str(out)],cwd=ROOT,capture_output=True,check=True))
            r=json.loads(out.read_text());assert r['all_pass'] and [(s['last_state'],s['observations']) for s in r['scenarios']]==want;times['glyph_cli'].append(ms)
        med={k:statistics.median(v) for k,v in times.items()}
        print(json.dumps({'exact':True,'workload':'two 100M-tick scenarios 62-bit mutually coupled Boolean state; 4 parity observation families','cpp_compile_ms':b,'glyph_prepare_ms':prep,'raw_ms':times,'median_ms':med,'native_details':native,'speedup_vs_tick':{k:med['cpp_tick']/med[k] for k in ('glyph_session','glyph_cli')},'speedup_vs_hand':med['cpp_hand']/med['glyph_session']},indent=2))
if __name__=='__main__':main()
